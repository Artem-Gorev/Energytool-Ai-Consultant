import logging
from backend.agent.base_action_handler import BaseActionHandler
from backend.api.llm_client import LLMClient
from backend.api.db_repository import DBRepository


class LeadService:

    def __init__(self, llm: LLMClient, repo: DBRepository, logger: logging.Logger | None = None) -> None:
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[LEAD]: LeadService.__init__")
        self.llm = llm
        self.repo = repo

    def process_lead(self, user_id: str, session_id: str, lead_data: dict) -> str:

        self.logger.debug("[LEAD]: LeadService.process_lead")
        self.repo.update_user_data(user_id, lead_data)

        full_history = self.repo.get_full_history(session_id)

        summary_prompt = (
            "Ты — ассистент менеджера по продажам. Составь краткое резюме диалога "
            "для пресейл-менеджера. Укажи проблему клиента, обсуждаемые услуги и суть запроса.\n\n"
            f"История диалога:\n{full_history}"
        )
        summary = self.llm.generate("Ты — эксперт по энергетике.", summary_prompt)

        self.repo.save_lead(user_id, session_id, summary)

        return "✅ Ваша заявка успешно передана менеджеру МТС Energytool. Он свяжется с вами в ближайшее время. Могу я помочь вам с чем-то еще?"


@BaseActionHandler.register("offer_lead")
class OfferLeadHandler(BaseActionHandler):
    def run(self) -> str:
        self.logger.debug("[LEAD]: OfferLeadHandler.run")
        return (
            "К сожалению, в моей базе знаний нет точной информации по этому вопросу. "
            "Чтобы вам помог специалист, давайте я оформлю заявку. "
            "Пожалуйста, напишите ваши: ФИО, номер телефона и название компании."
        )


@BaseActionHandler.register("collect_lead")
class CollectLeadHandler(BaseActionHandler):
    def run(self) -> str:

        self.logger.debug("[LEAD]: CollectLeadHandler.run")
        new_data = self.orchestrator.current_query.get("data", {})

        user_id = self.orchestrator.user_id
        db_user = self.repo.get_user(user_id) or {}

        merged_data = {
            "fio": new_data.get("fio") or db_user.get("fio"),
            "phone": new_data.get("phone") or db_user.get("phone"),
            "company": new_data.get("company") or db_user.get("company")
        }

        missing_fields = []
        if not merged_data["fio"]:
            missing_fields.append("ФИО")
        if not merged_data["phone"]:
            missing_fields.append("номер телефона")
        if not merged_data["company"]:
            missing_fields.append("название компании")

        if missing_fields:
            return (
                f"Почти готово! Пожалуйста, уточните: {', '.join(missing_fields)}. "
                "Это нужно, чтобы менеджер мог связаться с вами."
            )

        service = LeadService(self.llm, self.repo, logger=self.logger)
        return service.process_lead(
            user_id=user_id,
            session_id=self.orchestrator.session_id,
            lead_data=merged_data
        )
