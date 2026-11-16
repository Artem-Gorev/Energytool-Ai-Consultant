from __future__ import annotations

import logging
import urllib.error

from backend.agent.models import DependencyTimeout, Message
from backend.api.llm_client import LLMClient
from backend.core.proxy import DeadlineExceeded, GIGACHAT_CHAT_URL, GIGACHAT_OAUTH_URL, ModelProxy


class QwenClient(LLMClient):
    def __init__(self, proxy: ModelProxy | None = None, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[LLM]: QwenClient.__init__")
        self.proxy = proxy if proxy is not None else ModelProxy(logger=self.logger)

    def generate(self, system_prompt: str, user_prompt: str, history: list[Message] | None = None) -> str:
        self.logger.debug("[LLM]: Generating response")
        try:
            return self.proxy.generate([
                {"role": "system", "content": system_prompt},
                *(history or []),
                {"role": "user", "content": user_prompt},
            ])
        except DeadlineExceeded as error:
            raise DependencyTimeout("Consultant time budget exhausted") from error
        except urllib.error.HTTPError as error:
            stage = {
                GIGACHAT_OAUTH_URL: "GigaChat OAuth",
                GIGACHAT_CHAT_URL: "GigaChat generation",
            }.get(error.url, "Proxy generation")
            self.logger.warning("[LLM]: %s returned HTTP %s", stage, error.code)
            raise
