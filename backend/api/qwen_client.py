from __future__ import annotations

import logging
import urllib.error

from backend.agent.models import Message
from backend.api.llm_client import LLMClient
from backend.core.proxy import ModelProxy


class QwenClient(LLMClient):
    def __init__(self, proxy: ModelProxy | None = None, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[QWEN]: QwenClient.__init__")
        self.proxy = proxy if proxy is not None else ModelProxy(logger=self.logger)

    def generate(self, system_prompt: str, user_prompt: str, history: list[Message] | None = None) -> str:
        self.logger.debug("[QWEN]: QwenClient.generate")
        try:
            return self.proxy.generate([
                {"role": "system", "content": system_prompt},
                *(history or []),
                {"role": "user", "content": user_prompt},
            ])
        except urllib.error.HTTPError as error:
            self.logger.warning("[QWEN]: Generation API returned HTTP %s", error.code)
            raise
