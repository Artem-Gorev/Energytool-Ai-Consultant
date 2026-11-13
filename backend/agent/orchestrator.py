import json
import logging

from api.llm_client import LLMClient
from api.db_repository import DBRepository
from rag.rag import RAGService
from core.config import Config

import agent.handlers
import agent.lead_service
from agent.base_action_handler import BaseActionHandler

class Orchestrator:
    def __init__(
            self,
            llm_client: LLMClient,
            rag_service: RAGService,
            repo: DBRepository,
            config: Config,
            logger: logging.Logger
    ) -> None:
        self.llm_client = llm_client
        self.rag_service = rag_service
        self.repo = repo
        self.config = config
        self.logger = logger

        # Состояние текущего запроса
        self.current_query: dict = {}
        self.session_id: str | None = None
        self.user_id: str | None = None

    def process_user_message(self, user_text: str, session_id: str, user_id: str) -> str:
        """Главная точка входа для веб-слоя и скрипта автотестов"""
        self.session_id = session_id
        self.user_id = user_id

        # 1. Получаем историю диалога
        history = self.repo.get_history(session_id, limit=self.config.HISTORY_LIMIT)

        # 2. Отправляем запрос в LLM-Роутер
        router_prompt = self._build_router_prompt()
        raw_response = self.llm_client.generate(router_prompt, user_text, history)

        # 3. Парсим JSON
        self.current_query = self._parse_router_response(raw_response)

        # 4. Сохраняем сообщение пользователя в БД
        self.repo.add_message(session_id, "user", user_text)

        # 5. Роутинг в нужный хэндлер
        action = self.current_query.get("action", "clarify")
        answer = self._dispatch(action)

        # 6. Сохраняем ответ в БД
        self.repo.add_message(session_id, "assistant", answer)

        return answer

    def reset_context(self, session_id: str) -> str:
        """Обработка кнопки 'Новый диалог'"""
        owner = self.repo.get_session_owner(session_id)
        if not owner:
            self.logger.error(f"Не найден owner для сессии {session_id}")
            raise ValueError("Session not found")

        new_session_id = self.repo.create_session(owner["user_id"])
        self.logger.info(f"Создан новый диалог {new_session_id} для пользователя {owner['user_id']}")
        return new_session_id

    def _build_router_prompt(self) -> str:
        return """Ты — маршрутизатор (Router) для ИИ-консультанта МТС Energytool.
Твоя задача — проанализировать сообщение и вернуть СТРОГО ВАЛИДНЫЙ JSON без текста вокруг.

Доступные действия (action):
1. "consult" — пользователь задает вопрос по энергетике. Суть вопроса положи в "data": {"question": "..."}.
2. "clarify" — приветствие или размытый вопрос. Ответ в "reply_text".
3. "collect_lead" — пользователь диктует свои контакты. Вытащи "fio", "phone", "company" в "data".
4. "offer_lead" — пользователь согласен оставить заявку (ответил "Да"), но контактов еще нет.
5. "out_of_scope" — вопрос не про энергетику. Ответ в "reply_text".

ФОРМАТ ОТВЕТА:
{"action": "...", "data": {...}, "reply_text": "..."}"""

    def _parse_router_response(self, raw: str) -> dict:
        try:
            # Чистим markdown-теги (```json ... ```)
            clean = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            parsed = json.loads(clean)
            if "action" not in parsed:
                raise ValueError("Missing 'action' key")
            return parsed
        except Exception as e:
            self.logger.error(f"Ошибка парсинга JSON от LLM: {e}. Сырой ответ: {raw}")
            return {"action": "clarify", "reply_text": "Извините, я вас не совсем понял. Переформулируйте, пожалуйста."}

    def _dispatch(self, action: str) -> str:
        handler = BaseActionHandler.create(action, self)
        if not handler:
            self.logger.warning(f"Неизвестный action: {action}")
            return self.current_query.get("reply_text") or "Команда не распознана."

        try:
            return handler.run()
        except Exception as e:
            self.logger.error(f"Ошибка в хэндлере {action}: {e}", exc_info=True)
            return "Возникла техническая проблема. Пожалуйста, попробуйте еще раз."