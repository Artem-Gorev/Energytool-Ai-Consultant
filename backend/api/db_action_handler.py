import time
from abc import ABC, abstractmethod


class BaseActionHandler(ABC):
    _HANDLERS = {}

    def __init__(self, dispatcher):
        self.dispatcher = dispatcher
        self.logger = dispatcher.logger
        self.llm = dispatcher.llm_client
        self.rag = dispatcher.rag_service
        self.repo = dispatcher.repo

    @classmethod
    def create(cls, action: str, dispatcher) -> "BaseActionHandler | None":
        handler_cls = cls._HANDLERS.get(action)
        return handler_cls(dispatcher) if handler_cls else None

    @classmethod
    def register(cls, action: str):
        def decorator(handler_cls: type["BaseActionHandler"]):
            cls._HANDLERS[action] = handler_cls
            return handler_cls

        return decorator

    @abstractmethod
    def run(self) -> str:
        pass


@BaseActionHandler.register("consult")
class ConsultHandler(BaseActionHandler):
    def run(self) -> str:
        start_time = time.time()
        llm_output = self.dispatcher.current_query
        user_question = llm_output.get("data", {}).get("question", "")

        # 1. RAG Поиск
        chunks, confidence = self.rag.retrieve(user_question)

        # 2. Проверка на уверенность (Защита от галлюцинаций)
        if not chunks or confidence < 0.65:
            # Локальный импорт, чтобы избежать циклической зависимости
            from agent.lead_generation import OfferLeadHandler
            self.logger.info(f"[RAG] Низкая уверенность ({confidence}). Предлагаем заявку.")
            return OfferLeadHandler(self.dispatcher).run()

        # 3. Генерация ответа
        context_text = "\n\n".join([c['text'] for c in chunks])
        system_prompt = (
            "Ты — консультант МТС Energytool. Отвечай кратко (до 150 слов), "
            "только по предоставленному контексту. Если ответа нет, скажи об этом."
        )
        user_prompt = f"КОНТЕКСТ:\n{context_text}\n\nВОПРОС: {user_question}"

        answer = self.llm.generate(system_prompt, user_prompt)

        # 4. Логирование в Debug
        latency_ms = int((time.time() - start_time) * 1000)
        msg_id = self.repo.add_message(self.dispatcher.session_id, "assistant", answer)
        self.repo.log_debug(self.dispatcher.session_id, msg_id, latency_ms, chunks)

        return answer


@BaseActionHandler.register("clarify")
class ClarifyHandler(BaseActionHandler):
    def run(self) -> str:
        return self.dispatcher.current_query.get("reply_text", "Уточните, пожалуйста, вашу задачу.")


@BaseActionHandler.register("out_of_scope")
class OutOfScopeHandler(BaseActionHandler):
    def run(self) -> str:
        return self.dispatcher.current_query.get("reply_text", "Я консультирую только по продуктам МТС Energytool.")