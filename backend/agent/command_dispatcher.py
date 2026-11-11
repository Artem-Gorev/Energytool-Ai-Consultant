import json
import logging
# Импортируем модуль, чтобы сработали декораторы @BaseActionHandler.register
import api.db_action_handler as core


class CommandDispatcher:
    def __init__(self, llm_client, rag_service, repo, logger: logging.Logger):
        self.llm_client = llm_client
        self.rag_service = rag_service
        self.repo = repo
        self.logger = logger
        self.current_query = {}
        self.session_id = None
        self.user_id = None

    def process_user_message(self, user_text: str, session_id: str, user_id: str) -> str:
        self.session_id = session_id
        self.user_id = user_id
        history = self.repo.get_history(session_id)

        # ОБНОВЛЕННЫЙ ПРОМПТ РОУТЕРА
        router_prompt = """Ты — маршрутизатор (Router) для ИИ-консультанта МТС Energytool.
Твоя задача — проанализировать сообщение и вернуть СТРОГО ВАЛИДНЫЙ JSON.

Доступные действия (action):
1. "consult" — пользователь задает вопрос по энергетике. Суть вопроса положи в "data": {"question": "..."}.
2. "clarify" — пользователь поздоровался или задал размытый вопрос. Ответ в "reply_text".
3. "collect_lead" — пользователь диктует свои контакты (ФИО, телефон, компания). 
   Вытащи "fio", "phone", "company" в "data". Если чего-то нет — не добавляй этот ключ.
4. "offer_lead" — пользователь согласился оставить заявку (например, ответил "Да", "Давайте", "Ок" на предложение бота), но пока не дал контакты.
5. "out_of_scope" — вопрос не про энергетику. Ответ в "reply_text".

ФОРМАТ ОТВЕТА:
{"action": "...", "data": {...}, "reply_text": "..."}"""

        raw_response = self.llm_client.generate(router_prompt, user_text, history)

        try:
            # Очищаем от markdown-тегов
            clean_json = raw_response.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            self.current_query = json.loads(clean_json)
        except Exception as e:
            self.logger.error(f"JSON Parse Error: {e}. Raw: {raw_response}")
            self.current_query = {"action": "clarify", "reply_text": "Извините, я вас не понял."}

        action = self.current_query.get("action")
        self.repo.add_message(session_id, "user", user_text)

        # Ищем обработчик
        handler = core.handlers.BaseActionHandler.create(action, self)

        if not handler:
            answer = "Команда не распознана."
        else:
            answer = handler.run()

        self.repo.add_message(session_id, "assistant", answer)
        return answer