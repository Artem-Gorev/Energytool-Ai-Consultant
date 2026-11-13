import json
import os
import time
import urllib.error
import urllib.request


class ModelProxy:
    def __init__(self):
        self.base_url = (os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "").rstrip("/")
        self.api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
        self.model = os.getenv("LLM_MODEL") or os.getenv("OPENAI_MODEL") or os.getenv("GEN_MODEL")

    def request(self, route: str, payload: dict) -> dict:
        if not self.base_url or not self.api_key:
            raise RuntimeError("The platform proxy URL and key are required")
        request = urllib.request.Request(
            f"{self.base_url}/{route}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        for attempt in range(2):
            try:
                with urllib.request.urlopen(request, timeout=45) as response:
                    return json.load(response)
            except urllib.error.HTTPError as error:
                if attempt or (error.code != 429 and not 500 <= error.code < 600):
                    raise
            except (TimeoutError, urllib.error.URLError):
                if attempt:
                    raise
            time.sleep(0.5)

    def generate(self, messages: list[dict]) -> str:
        if not self.model:
            raise RuntimeError("Set LLM_MODEL, OPENAI_MODEL or GEN_MODEL")
        payload = self.request("chat/completions", {
            "model": self.model,
            "messages": messages,
            "temperature": float(os.getenv("TEMPERATURE", "0.1")),
            "max_tokens": int(os.getenv("MAX_TOKENS", "450")),
        })
        return payload["choices"][0]["message"]["content"].strip()

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        payload = self.request("embeddings", {"model": model, "input": texts})
        rows = sorted(payload["data"], key=lambda row: row["index"])
        if [row["index"] for row in rows] != list(range(len(texts))):
            raise ValueError("The proxy did not return one embedding per input")
        return [row["embedding"] for row in rows]
