from abc import ABC, abstractmethod
from typing import Optional


class LLMClient(ABC):
    """Абстрактный интерфейс для любой LLM"""

    @abstractmethod
    def generate(
            self,
            system_prompt: str,
            user_prompt: str,
            history: Optional[list[dict]] = None
    ) -> str:
        """
        Генерирует ответ на основе системного промпта, вопроса пользователя и истории.
        Возвращает строку (текст ответа или JSON).
        """
        pass