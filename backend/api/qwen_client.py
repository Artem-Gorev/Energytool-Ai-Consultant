import os
from typing import Optional
from openai import OpenAI
from api.llm_client import BaseLLMClient


class QwenClient(BaseLLMClient):
    def __init__(self) -> None:
        # Берем данные из окружения (как требует регламент)
        base_url = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL")
        api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
        self.model = os.getenv("LLM_MODEL") or os.getenv("OPENAI_MODEL") or "qwen3.8-27b"

        # Инициализируем клиент OpenAI, но направляем его на прокси организаторов
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=30.0,
            max_retries=3
        )

    def generate(
            self,
            system_prompt: str,
            user_prompt: str,
            history: Optional[list[dict]] = None
    ) -> str:
        # Собираем сообщения
        messages = [{"role": "system", "content": system_prompt}]

        if history:
            for msg in history:
                # Защита от мусора в истории
                if msg.get("role") in ["user", "assistant"]:
                    messages.append({"role": msg["role"], "content": msg["content"]})

        messages.append({"role": "user", "content": user_prompt})

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.1,  # Низкая температура для стабильного JSON
                max_tokens=1024
            )
            return response.choices[0].message.content
        except Exception as e:
            print(f"[LLM ERROR] {e}")
            # В случае падения сети возвращаем пустой JSON, чтобы Оркестратор не упал
            return '{"action": "clarify", "reply_text": "Произошла ошибка связи с нейросетью. Повторите вопрос."}'