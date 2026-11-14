import logging
import http.client
import json
import math
import os
import time
import urllib.error
import urllib.request


class EmptyCompletion(ValueError):
    pass


class TruncatedCompletion(ValueError):
    pass


class ModelProxy:
    def __init__(self, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[PROXY]: ModelProxy.__init__")
        self.base_url = (os.getenv("LLM_BASE_URL") or os.getenv(
            "OPENAI_BASE_URL") or os.getenv("BASE_URL") or "").rstrip("/")
        self.api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
        self.model = os.getenv("LLM_MODEL") or os.getenv("OPENAI_MODEL") or os.getenv("GEN_MODEL")

    def request(self, route: str, payload: dict, *, timeout: float = 45, attempts: int = 2) -> dict:
        self.logger.debug("[PROXY]: ModelProxy.request")
        if not self.base_url or not self.api_key:
            raise RuntimeError("The platform proxy URL and key are required")
        request = urllib.request.Request(
            f"{self.base_url}/{route}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        for attempt in range(attempts):
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return json.load(response)
            except urllib.error.HTTPError as error:
                if attempt == attempts - 1 or (error.code != 429 and not 500 <= error.code < 600):
                    raise
            except (OSError, http.client.HTTPException) as error:
                if attempt == attempts - 1:
                    raise urllib.error.URLError(error) from error
            time.sleep(0.5)

    def generate(self, messages: list[dict]) -> str:
        self.logger.debug("[PROXY]: ModelProxy.generate")
        if not self.model:
            raise RuntimeError("Set LLM_MODEL, OPENAI_MODEL or GEN_MODEL")
        payload = self.request("chat/completions", {
            "model": self.model,
            "messages": messages,
            "temperature": float(os.getenv("TEMPERATURE", "0.1")),
            "max_tokens": int(os.getenv("MAX_TOKENS", "1024")),
        })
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
        payload = self.request("embeddings", {"model": model, "input": texts}, timeout=timeout, attempts=attempts)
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
        }, timeout=timeout, attempts=1)

        scores = {}
        rows = payload.get("results", payload.get("data")) if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise ValueError("Invalid reranker response: expected results")
        for row in rows:
            index = row.get("index") if isinstance(row, dict) else None
            score = row.get("relevance_score") if isinstance(row, dict) else None
            if type(index) is not int or not 0 <= index < len(documents) or index in scores:
                raise ValueError("Invalid or duplicate document index in reranker response")
            if type(score) not in {int, float} or not math.isfinite(score):
                raise ValueError("Invalid relevance score in reranker response")
            scores[index] = float(score)
        if len(scores) != len(documents):
            raise ValueError("The reranker did not return one score per document")
        return [scores[index] for index in range(len(documents))]
