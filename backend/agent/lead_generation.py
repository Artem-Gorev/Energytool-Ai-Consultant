import logging
from api.db_action_handler import BaseActionHandler

logger = logging.getLogger("EnergyBot")


class LeadService:
    """
    Сервис для работы с лидами (заявками).
    Инкапсулирует логику генерации саммари и сохранения в БД.
    """

    def __init__(self, llm_client, repo):
        self.llm = llm_client
        self.repo = repo

    def process_lead(self, user_id: str, session_id: str, lead_data: dict) -> str:
        # 1. Генерируем краткое резюме диалога для менеджера
        history = self.repo.get_history(session_id)
        summary_prompt = (
            "Ты — ассистент менеджера по продажам. Составь краткое резюме диалога "
            "для пресейл-менеджера по следующей истории. Укажи проблему клиента, "
            "обсуждаемые услуги и суть запроса.\n\n"
            f"История диалога:\n{history}"
        )
        summary = self.llm.generate(
            system_prompt="Ты — эксперт по энергетике.",
            user_prompt=summary_prompt
        )

        # 2. Сохраняем заявку в БД
        self.repo.save_lead(
            user_id=user_id,
            session_id=session_id,
            lead_data={
                "fio": lead_data.get("fio"),
                "phone": lead_data.get("phone"),
                "company": lead_data.get("company"),
                "summary": summary
            }
        )

        logger.info(f"[LEAD] Создана заявка для пользователя {user_id} в сессии {session_id}")

        # 3. Возвращаем ответ пользователю
        return (
            "✅ Ваша заявка успешно передана менеджеру МТС Energytool. "
            "Он свяжется с вами в ближайшее время. "
            "Могу я помочь вам с чем-то еще?"
        )


@BaseActionHandler.register("offer_lead")
class OfferLeadHandler(BaseActionHandler):
    """
    Вызывается, когда бот не может ответить по базе знаний.
    Предлагает оставить контакты и переводит диалог в режим сбора данных.
    """

    def run(self) -> str:
        return (
            "К сожалению, в моей базе знаний нет точной информации по этому вопросу. "
            "Чтобы вам помог специалист, давайте я оформлю заявку. "
            "Пожалуйста, напишите ваши: ФИО, номер телефона и название компании."
        )


@BaseActionHandler.register("collect_lead")
class CollectLeadHandler(BaseActionHandler):
    """
    Вызывается, когда пользователь предоставил контакты.
    Проверяет заполненность полей и вызывает LeadService.
    """

    def run(self) -> str:
        data = self.dispatcher.current_query.get("data", {})

        # Проверяем, все ли поля заполнены
        missing_fields = []
        if not data.get("fio"):
            missing_fields.append("ФИО")
        if not data.get("phone"):
            missing_fields.append("номер телефона")
        if not data.get("company"):
            missing_fields.append("название компании")

        # Если есть пропуски — просим их восполнить
        if missing_fields:
            return (
                f"Почти готово! Пожалуйста, уточните: {', '.join(missing_fields)}. "
                "Это нужно, чтобы менеджер мог связаться с вами."
            )

        # Если все данные есть — обрабатываем заявку
        lead_service = LeadService(self.llm, self.repo)
        return lead_service.process_lead(
            user_id=self.dispatcher.user_id,
            session_id=self.dispatcher.session_id,
            lead_data=data
        )