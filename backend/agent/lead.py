import json
import logging
import re
from dataclasses import asdict
from uuid import NAMESPACE_URL, uuid5

from backend.agent.model_output import InvalidModelOutput, parse_object, required_text
from backend.agent.models import Contacts, Consultation, LeadCard, LeadSummary, LLM, TurnInput
from backend.agent.prompts import SUMMARY


PHONE_FORMAT = re.compile(r"\+?[0-9() .\-\u00a0\u202f]+")
SUMMARY_FIELDS = {"need", "details", "recommendations", "open_questions"}


def merge_contacts(fields: dict[str, object], user_text: str, draft: Contacts) -> Contacts:
    logging.getLogger(__name__).debug("[LEAD]: merge_contacts")
    values = {}
    for name in ("phone", "fio", "company"):
        candidate = fields[name]
        if candidate is None:
            continue
        # Optional identity fields must never invalidate an otherwise usable phone.
        if name != "phone" and (not isinstance(candidate, str) or not candidate.strip()
                                or candidate.strip() not in user_text):
            continue
        value = required_text(candidate)
        if value not in user_text:
            raise InvalidModelOutput("contact_not_in_current_message")
        if name != "phone" and len(value) <= 200 and any(c.isalpha() for c in value):
            values[name] = value
        if name == "phone":
            if not PHONE_FORMAT.fullmatch(value):
                continue
            digits = re.sub(r"[^0-9]", "", value)
            if 10 <= len(digits) <= 15 and len(set(digits)) > 1:
                values[name] = ("+" if value.startswith("+") else "") + digits
    return Contacts(**(asdict(draft) | values))


def build_lead(
    llm: LLM, turn: TurnInput, contacts: Contacts, logger: logging.Logger
) -> LeadCard:
    logging.getLogger(__name__).debug("[LEAD]: build_lead")
    consultation = turn.state.consultation
    try:
        payload = {
            "latest_message": turn.text,
            "latest_consultation": asdict(consultation) if consultation else None,
        }
        result = parse_object(llm.generate(SUMMARY, json.dumps(payload, ensure_ascii=False), list(turn.history)))
        if result.keys() != SUMMARY_FIELDS:
            raise InvalidModelOutput("invalid_summary_fields")
        summary = LeadSummary(
            need=required_text(result["need"]),
            details=_text_items(result["details"]),
            recommendations=_text_items(result["recommendations"]),
            open_questions=_text_items(result["open_questions"]),
        )
    except (ValueError, RuntimeError, OSError) as exc:
        logger.warning("[LEAD]: Summary failed (%s)", type(exc).__name__)
        summary = _fallback_summary(consultation)

    identity = json.dumps([turn.session_id, turn.turn_id], ensure_ascii=False)
    return LeadCard(str(uuid5(NAMESPACE_URL, identity)), turn.session_id, contacts, summary)


def _text_items(value: object) -> tuple[str, ...]:
    logging.getLogger(__name__).debug("[LEAD]: _text_items")
    if not isinstance(value, list):
        raise InvalidModelOutput("expected_text_list")
    return tuple(required_text(item) for item in value)


def _fallback_summary(consultation: Consultation | None) -> LeadSummary:
    logging.getLogger(__name__).debug("[LEAD]: _fallback_summary")
    if consultation is None:
        return LeadSummary("Запрос на связь с менеджером", (), (), ("Уточнить задачу клиента.",))
    recommendations = (consultation.recommendation,) if consultation.recommendation else ()
    return LeadSummary(
        consultation.search_query,
        (consultation.user_request,),
        recommendations,
        ("Подтвердить актуальную задачу и вводные с клиентом.",),
    )
