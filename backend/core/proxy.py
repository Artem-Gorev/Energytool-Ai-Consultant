import logging
import http.client
import json
import math
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from uuid import uuid4
from backend.core.config import env, number


CLOUDFLARE_BGE = "@cf/baai/bge-m3"
CLOUDFLARE_QWEN = "@cf/qwen/qwen3-embedding-0.6b"
GIGACHAT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
GIGACHAT_CHAT_URL = "https://api.giga.chat/v1/chat/completions"
TURN_DEADLINE = ContextVar("turn_deadline", default=math.inf)


class EmptyCompletion(ValueError):
    pass


class TruncatedCompletion(ValueError):
    pass


class DeadlineExceeded(TimeoutError):
    pass


@contextmanager
def model_turn_budget():
    seconds = number("CONSULTANT_TURN_TIMEOUT_SECONDS", 7.0, 0.1, 8.0, float)
    token = TURN_DEADLINE.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        TURN_DEADLINE.reset(token)


class ModelProxy:
    def __init__(self, logger: logging.Logger | None = None, *, direct_providers: bool = False):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[PROXY]: ModelProxy.__init__")
        self.base_url = (env("LLM_BASE_URL") or env("OPENAI_BASE_URL") or env("BASE_URL")).rstrip("/")
        self.api_key = env("LLM_API_KEY") or env("OPENAI_API_KEY")
        self.model = env("LLM_MODEL") or env("OPENAI_MODEL") or env("GEN_MODEL")
        self.embedding_key = env("EMBEDDER_API_KEY", self.api_key)
        self.reranker_key = env("RERANKER_API_KEY", self.api_key)
        self.deadline = math.inf
        self.cloudflare_account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "") if direct_providers else ""
        self.cloudflare_token = os.getenv("CLOUDFLARE_API_TOKEN", "") if direct_providers else ""
        self.gigachat_credentials = os.getenv("GIGACHAT_CREDENTIALS", "") if direct_providers else ""
        self.gigachat_model = os.getenv("GIGACHAT_MODEL") or "GigaChat-2"
        self.gigachat_scope = os.getenv("GIGACHAT_SCOPE") or "GIGACHAT_API_PERS"
        self._gigachat_context = None
        if self.gigachat_credentials:
            self._gigachat_context = ssl.create_default_context()
            if ca_bundle := os.getenv("GIGACHAT_CA_BUNDLE_FILE"):
                self._gigachat_context.load_verify_locations(cafile=ca_bundle)
        self._gigachat_token = ""
        self._gigachat_expires_at = 0.0
        self._gigachat_lock = Lock()

    @property
    def embedding_model(self) -> str:
        default = CLOUDFLARE_BGE if self.cloudflare_account or self.cloudflare_token else "baai/bge-m3"
        return env("EMB_MODEL", default)

    def validate_server_configuration(self) -> None:
        if not self.gigachat_credentials and not all((self.base_url, self.api_key, self.model)):
            raise RuntimeError("Set GIGACHAT_CREDENTIALS or configure the platform generation proxy")
        if self.embedding_model.startswith("@cf/"):
            if not re.fullmatch(r"[0-9a-fA-F]{32}", self.cloudflare_account) or not self.cloudflare_token:
                raise RuntimeError("Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN for Workers AI")

    def request(self, route: str, payload: dict, *, timeout: float = 45, attempts: int = 2,
                key: str | None = None) -> dict:
        self.logger.debug("[PROXY]: ModelProxy.request")
        if not self.base_url or not (key or self.api_key):
            raise RuntimeError("The platform proxy URL and key are required")
        return self._post_json(f"{self.base_url}/{route}", key or self.api_key, payload,
                               timeout=timeout, attempts=attempts)

    def _post_json(
        self, url: str, token: str, payload: dict, *, timeout: float = 45, attempts: int = 2,
        context: ssl.SSLContext | None = None,
    ) -> dict:
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            method="POST",
        )
        return self._send(request, timeout=timeout, attempts=attempts, context=context)

    def _send(
        self, request: urllib.request.Request, *, timeout: float, attempts: int,
        context: ssl.SSLContext | None = None,
    ) -> dict:
        turn_deadline = TURN_DEADLINE.get()
        deadline = min(self.deadline, turn_deadline)
        attempts = 1 if math.isfinite(turn_deadline) else attempts
        for attempt in range(attempts):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DeadlineExceeded("Model time budget exhausted")
            try:
                with urllib.request.urlopen(request, timeout=min(timeout, remaining), context=context) as response:
                    payload = json.load(response)
                    if time.monotonic() >= deadline:
                        raise DeadlineExceeded("Model time budget exhausted")
                    return payload
            except urllib.error.HTTPError as error:
                if attempt == attempts - 1 or (error.code != 429 and not 500 <= error.code < 600):
                    raise
            except (OSError, http.client.HTTPException) as error:
                deadline_timeout = isinstance(error, TimeoutError) and remaining <= timeout
                if deadline_timeout or time.monotonic() >= deadline or isinstance(error, DeadlineExceeded):
                    raise DeadlineExceeded("Model time budget exhausted") from error
                if attempt == attempts - 1:
                    raise urllib.error.URLError(error) from error
            time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))

    def _gigachat_access_token(self, context: ssl.SSLContext, *, rejected_token: str | None = None) -> str:
        with self._gigachat_lock:
            if self._gigachat_token != rejected_token and time.time() < self._gigachat_expires_at - 30:
                return self._gigachat_token
            request = urllib.request.Request(
                GIGACHAT_OAUTH_URL,
                data=urllib.parse.urlencode({"scope": self.gigachat_scope}).encode("ascii"),
                headers={
                    "Authorization": f"Basic {self.gigachat_credentials}",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                    "RqUID": str(uuid4()),
                },
                method="POST",
            )
            response = self._send(request, timeout=15, attempts=2, context=context)
            try:
                token = response["access_token"]
                expires_at = float(response["expires_at"])
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError("Invalid GigaChat OAuth response") from error
            if expires_at >= 1e12:
                expires_at /= 1000
            if not isinstance(token, str) or not token or not math.isfinite(expires_at) or expires_at <= time.time():
                raise ValueError("Invalid GigaChat access token or expiry")
            self._gigachat_token = token
            self._gigachat_expires_at = expires_at
            return token

    def _gigachat_completion(self, payload: dict) -> dict:
        context = self._gigachat_context
        token = self._gigachat_access_token(context)
        try:
            return self._post_json(GIGACHAT_CHAT_URL, token, payload, context=context)
        except urllib.error.HTTPError as error:
            if error.code != 401:
                raise
            error.close()
        token = self._gigachat_access_token(context, rejected_token=token)
        return self._post_json(GIGACHAT_CHAT_URL, token, payload, context=context)

    def generate(self, messages: list[dict], *, token_limit: int | None = None,
                 timeout: float = 45, attempts: int = 2) -> str:
        self.logger.debug("[PROXY]: ModelProxy.generate")
        model = self.gigachat_model if self.gigachat_credentials else self.model
        if not model:
            raise RuntimeError("Set LLM_MODEL, OPENAI_MODEL or GEN_MODEL")
        body = {
            "model": model,
            "messages": messages,
            "temperature": number("TEMPERATURE", 0.0, 0.0, 2.0, float),
            "max_tokens": number("MAX_TOKENS", 2048, 1, 32768),
        }
        if token_limit is not None:
            body["max_tokens"] = min(body["max_tokens"], max(1, token_limit))
        if self.gigachat_credentials:
            payload = self._gigachat_completion(body)
        else:
            payload = self.request("chat/completions", body, timeout=timeout, attempts=attempts)
        try:
            choice = payload["choices"][0]
            content = choice["message"].get("content")
            finish_reason = choice.get("finish_reason")
        except (KeyError, IndexError, TypeError, AttributeError) as error:
            raise ValueError("Invalid chat completion response") from error
        if finish_reason == "length":
            raise TruncatedCompletion("Chat completion reached the token limit")
        if not isinstance(content, str) or not content.strip():
            raise EmptyCompletion("Chat completion has no final text")
        return content.strip()

    def embed(self, model: str, texts: list[str], *, timeout: float = 45, attempts: int = 2) -> list[list[float]]:
        self.logger.debug("[PROXY]: ModelProxy.embed")
        body = {"model": model, "input": texts}
        if model.startswith("@cf/") and self.cloudflare_token:
            url = f"https://api.cloudflare.com/client/v4/accounts/{self.cloudflare_account}/ai/v1/embeddings"
            payload = self._post_json(url, self.cloudflare_token, body, timeout=timeout, attempts=attempts)
        else:
            payload = self.request("embeddings", body, timeout=timeout, attempts=attempts, key=self.embedding_key)
        try:
            rows = sorted(payload["data"], key=lambda row: row["index"])
            embeddings = [row["embedding"] for row in rows]
        except (KeyError, TypeError) as error:
            raise ValueError("Invalid embedding response") from error
        if [row["index"] for row in rows] != list(range(len(texts))):
            raise ValueError("The proxy did not return one embedding per input")
        return embeddings

    def rerank(self, model: str, query: str, documents: list[str], *, timeout: float = 15) -> list[float]:
        self.logger.debug("[PROXY]: ModelProxy.rerank")
        if not documents:
            return []
        route = (os.getenv("RERANKER_ENDPOINT") or "rerank").strip("/")
        payload = self.request(route, {
            "model": model,
            "query": query,
            "documents": documents,
            "top_n": len(documents),
        }, timeout=timeout, attempts=1, key=self.reranker_key)

        scores = {}
        rows = payload.get("results", payload.get("data")) if isinstance(payload, dict) else None
        if not isinstance(rows, list) or not rows:
            raise ValueError("Invalid reranker response: expected results")
        for row in rows:
            index = row.get("index") if isinstance(row, dict) else None
            score = row.get("relevance_score", row.get("score")) if isinstance(row, dict) else None
            if type(index) is not int or not 0 <= index < len(documents) or index in scores:
                raise ValueError("Invalid or duplicate document index in reranker response")
            if score is not None and (type(score) not in {int, float} or not math.isfinite(score)):
                raise ValueError("Invalid relevance score in reranker response")
            scores[index] = float(score) if score is not None else None
        if any(score is None for score in scores.values()):
            scores = {index: -float(position) for position, index in enumerate(scores)}
        floor = min(scores.values()) - 1.0
        return [scores.get(index, floor) for index in range(len(documents))]
