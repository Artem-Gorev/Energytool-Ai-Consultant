import json
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from hmac import compare_digest
from typing import Annotated

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StringConstraints

from backend.agent.lead import PHONE_FORMAT
from backend.agent.models import Contacts

router = APIRouter(prefix="/api")
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,100}$")]


class HistoryRequest(BaseModel):
    client_token: Identifier
    session_id: Identifier | None = None


class SessionRequest(HistoryRequest):
    session_id: Identifier


class LeadRequest(SessionRequest):
    request_id: Identifier
    phone: str | None = None
    name: str | None = None
    company: str | None = None


def api_error(status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code}}, status_code=status)


def review_allowed(request: Request, *, required: bool = True) -> bool:
    token = os.getenv("PROJECT_API_REVIEW_TOKEN", "")
    if not token:
        return not required
    expected = f"Bearer {token}".encode()
    return compare_digest(request.headers.get("authorization", "").encode(), expected)


def iso_timestamp(timestamp: str) -> str:
    value = datetime.fromisoformat(timestamp)
    return value.replace(tzinfo=value.tzinfo or timezone.utc).isoformat()


def message_data(row: dict) -> dict:
    message = {
        "id": str(row["id"]), "role": row["role"], "text": row["text"], "created_at": iso_timestamp(row["created_at"]),
    }
    if row["response"]:
        message["debug"] = json.loads(row["response"])["debug"]
    return message


def session_title(title: str | None) -> str:
    value = " ".join((title or "").split()) or "Диалог"
    return value if len(value) <= 96 else value[:95] + "…"


@router.post("/chat/history")
def history(body: HistoryRequest, request: Request):
    repo = request.app.state.repo
    if body.session_id is None:
        return {"sessions": [
            {"id": row["id"], "updated_at": iso_timestamp(row["updated_at"]), "title": session_title(row["title"])}
            for row in repo.list_sessions(body.client_token)
        ]}
    try:
        repo.owned_session(body.client_token, body.session_id)
    except LookupError:
        return api_error(410, "session_unavailable")
    rows = repo.chat_messages(body.session_id)
    session = {"id": body.session_id, "messages": [message_data(row) for row in rows]}
    state = repo.get_dialog_state(body.session_id)
    lead_id = repo.get_lead_id(body.session_id)
    if lead_id:
        action = {"type": "lead_created", "lead_id": lead_id}
        for row in reversed(rows):
            stored = json.loads(row["response"]).get("action", {}) if row["response"] else {}
            is_confirmation = row["role"] == "assistant" and row["text"] == "Заявка оформлена."
            if stored.get("type") == "lead_created" or is_confirmation:
                action["message_id"] = str(row["id"])
                break
        session["action"] = action
    elif state.draft is not None:
        session["action"] = {"type": "open_lead_form"}
    elif state.lead_offered:
        session["action"] = {"type": "offer_lead"}
        message = next((row for row in reversed(rows) if row["role"] == "assistant"), None)
        if message:
            session["action"]["message_id"] = str(message["id"])
    return {"session": session}


@router.post("/chat/history/delete")
def delete_history(body: SessionRequest, request: Request):
    try:
        request.app.state.repo.delete_session(body.client_token, body.session_id)
    except LookupError:
        return api_error(410, "session_unavailable")
    return {"status": "deleted"}


def normalize_phone(value: str | None) -> str | None:
    cleaned = (value or "").strip()
    if not PHONE_FORMAT.fullmatch(cleaned):
        return None
    digits = re.sub(r"[^0-9]", "", cleaned)
    if not 10 <= len(digits) <= 15:
        return None
    if cleaned.startswith("+"):
        return "+" + digits
    if len(digits) == 10:
        return "+7" + digits
    if len(digits) == 11 and digits.startswith("8"):
        return "+7" + digits[1:]
    return "+" + digits


def resolve_lead(body: LeadRequest, request: Request, contacts: Contacts | None):
    try:
        user_id = request.app.state.repo.owned_session(body.client_token, body.session_id)
        return request.app.state.orchestrator.resolve_lead(body.session_id, user_id, body.request_id, contacts)
    except LookupError:
        return api_error(410, "session_unavailable")
    except ValueError:
        return api_error(409, "lead_not_requested")


@router.post("/lead")
def create_lead(body: LeadRequest, request: Request):
    phone = normalize_phone(body.phone)
    if phone is None:
        return api_error(422, "phone_invalid")
    contacts = Contacts(phone, (body.name or "").strip()[:120] or None, (body.company or "").strip()[:120] or None)
    return resolve_lead(body, request, contacts)


@router.post("/lead/cancel")
def cancel_lead(body: LeadRequest, request: Request):
    return resolve_lead(body, request, None)


def lead_data(row: dict) -> dict:
    raw_summary = row["summary"] or ""
    try:
        summary = json.loads(raw_summary)
    except ValueError:
        summary = None
    if not isinstance(summary, dict):
        summary = {"need": raw_summary}
    return {
        "id": str(row["id"]), "session_id": row["session_id"], "created_at": iso_timestamp(row["created_at"]),
        "contact": {"phone": row["phone"], "name": row["fio"], "company": row["company"]},
        "summary": {
            "need": summary.get("need"),
            "context": "\n".join(summary.get("details", [])),
            "recommendation": "\n".join(summary.get("recommendations", [])),
            "open_questions": "\n".join(summary.get("open_questions", [])),
        },
    }


@router.get("/review")
def review(request: Request):
    if not review_allowed(request):
        return api_error(401, "review_locked")
    repo = request.app.state.repo
    messages = defaultdict(list)
    for row in repo.chat_messages():
        messages[row["session_id"]].append(message_data(row))
    return {
        "sessions": [
            {
                "id": row["id"], "created_at": iso_timestamp(row["created_at"]),
                "updated_at": iso_timestamp(row["updated_at"]),
                "lead_id": str(row["lead_id"]) if row["lead_id"] is not None else None,
                "messages": messages[row["id"]],
            }
            for row in repo.list_sessions()
        ],
        "leads": [lead_data(row) for row in repo.get_leads(include_session=True)],
    }
