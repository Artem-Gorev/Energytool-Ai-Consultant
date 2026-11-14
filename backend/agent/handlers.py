import time
from backend.agent.base_action_handler import BaseActionHandler
from backend.agent.lead_service import OfferLeadHandler


@BaseActionHandler.register("consult")
class ConsultHandler(BaseActionHandler):
    def run(self) -> str:
        self.logger.debug("[HANDLER]: ConsultHandler.run")
        start_time = time.time()

        current_query = self.orchestrator.current_query
        question = current_query.get("data", {}).get("question", "")

        chunks, confidence = self.rag.retrieve(question)

        if not chunks or confidence < self.orchestrator.config.CONFIDENCE_THRESHOLD:
            self.logger.info("[RAG]: Низкая уверенность (%s). Переход к лидогенерации", confidence)

            return OfferLeadHandler(self.orchestrator).run()

        context_text = "\n\n".join([f"[Источник: {c.get('source', 'База')}]\n{c.get('text')}" for c in chunks])

        system_prompt = (
            "Ты — ИИ-консультант МТС Energytool. Отвечай кратко (до 150 слов), "
            "простым языком. Используй ТОЛЬКО предоставленный контекст. "
            "Если в контексте нет ответа, скажи об этом."
        )
        user_prompt = f"КОНТЕКСТ:\n{context_text}\n\nВОПРОС КЛИЕНТА: {question}"

        answer = self.llm.generate(system_prompt, user_prompt)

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

        self.logger.debug("[HANDLER]: ClarifyHandler.run")
        return self.orchestrator.current_query.get(
            "reply_text", "Уточните, пожалуйста, вашу задачу."
        )


@BaseActionHandler.register("out_of_scope")
class OutOfScopeHandler(BaseActionHandler):
    def run(self) -> str:

        self.logger.debug("[HANDLER]: OutOfScopeHandler.run")
        return self.orchestrator.current_query.get(
            "reply_text", "Извините, я консультирую только по продуктам и услугам МТС Energytool."
        )
