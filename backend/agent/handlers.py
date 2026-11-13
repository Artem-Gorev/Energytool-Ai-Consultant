import time
from agent.base_action_handler import BaseActionHandler


@BaseActionHandler.register("consult")
class ConsultHandler(BaseActionHandler):
    def run(self) -> str:
        start_time = time.time()

        # Достаем данные, которые сформировал Оркестратор
        current_query = self.orchestrator.current_query
        question = current_query.get("data", {}).get("question", "")

        # 1. Ищем в RAG
        chunks, confidence = self.rag.retrieve(question)

        # 2. Защита от галлюцинаций: если уверенность низкая — предлагаем лид
        if not chunks or confidence < self.orchestrator.config.CONFIDENCE_THRESHOLD:
            self.logger.info(f"[RAG] Низкая уверенность ({confidence}). Переход к лидогенерации.")
            # Ленивый импорт, чтобы избежать циклической зависимости
            from agent.lead_service import OfferLeadHandler
            return OfferLeadHandler(self.orchestrator).run()

        # 3. Формируем контекст и генерируем ответ
        context_text = "\n\n".join([f"[Источник: {c.get('source', 'База')}]\n{c.get('text')}" for c in chunks])

        system_prompt = (
            "Ты — ИИ-консультант МТС Energytool. Отвечай кратко (до 150 слов), "
            "простым языком. Используй ТОЛЬКО предоставленный контекст. "
            "Если в контексте нет ответа, скажи об этом."
        )
        user_prompt = f"КОНТЕКСТ:\n{context_text}\n\nВОПРОС КЛИЕНТА: {question}"

        answer = self.llm.generate(system_prompt, user_prompt)

        # 4. Логируем время ответа (для Debug-панели)
        latency_ms = int((time.time() - start_time) * 1000)
        self.repo.add_message(
            session_id=self.orchestrator.session_id,
            role="assistant",
            content=answer,
            latency_ms=latency_ms
        )

        return answer


@BaseActionHandler.register("clarify")
class ClarifyHandler(BaseActionHandler):
    def run(self) -> str:
        # Возвращаем уточняющий вопрос, который сгенерировала LLM
        return self.orchestrator.current_query.get(
            "reply_text", "Уточните, пожалуйста, вашу задачу."
        )


@BaseActionHandler.register("out_of_scope")
class OutOfScopeHandler(BaseActionHandler):
    def run(self) -> str:
        # Вежливый отказ, если вопрос не по теме
        return self.orchestrator.current_query.get(
            "reply_text", "Извините, я консультирую только по продуктам и услугам МТС Energytool."
        )