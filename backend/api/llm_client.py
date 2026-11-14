from abc import ABC, abstractmethod
from typing import Optional


class LLMClient(ABC):

    @abstractmethod
    def generate(
            self,
            system_prompt: str,
            user_prompt: str,
            history: Optional[list[dict]] = None
    ) -> str:
        pass
