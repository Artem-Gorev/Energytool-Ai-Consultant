import json
import logging
import re
from dataclasses import asdict
from uuid import NAMESPACE_URL, uuid5

from backend.agent.model_output import InvalidModelOutput, parse_object, required_text
from backend.agent.models import Contacts, Consultation, LeadCard, LeadSummary, LLM, TurnInput
from backend.agent.prompts import SUMMARY


PHONE_FORMAT = re.compile(r"\+?[0-9() .\-\u00a0\u202f]+")
PHONE_IN_MESSAGE = re.compile(r"(?<![\w+])\+?[0-9][0-9() .\-\u00a0\u202f]*(?!\w)")
SUMMARY_FIELDS = {"need", "details", "recommendations", "open_questions"}


def normalize_phone(value: str | None) -> str | None:
    cleaned = (value or "").strip()
    if not PHONE_FORMAT.fullmatch(cleaned):
        return None
    digits = re.sub(r"[^0-9]", "", cleaned)
    if not 10 <= len(digits) <= 15:
        return None
    if not cleaned.startswith("+"):
        if len(digits) == 10:
            digits = "7" + digits
        elif len(digits) == 11 and digits.startswith("8"):
            digits = "7" + digits[1:]
    return "+" + digits


def merge_contacts(fields: dict[str, object], user_text: str, draft: Contacts) -> Contacts:
    logging.getLogger(__name__).debug("[LEAD]: merge_contacts")
    values = {}
    for name in ("phone", "fio", "company"):
        candidate = fields[name]
        if candidate is None:
            continue
        if name != "phone" and (not isinstance(candidate, str) or not candidate.strip()
                                or candidate.strip() not in user_text):
            continue
        value = required_text(candidate)
        if name != "phone" and len(value) <= 200 and any(c.isalpha() for c in value):
            values[name] = value
        if name == "phone":
            phone = normalize_phone(value)
            if phone is None:
                continue
            if phone not in {normalize_phone(match.group()) for match in PHONE_IN_MESSAGE.finditer(user_text)}:
                raise InvalidModelOutput("contact_not_in_current_message")
            values[name] = phone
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
