import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.agent.engine import ConsultantEngine
from backend.agent.models import DependencyTimeout
from backend.agent.orchestrator import Orchestrator
from backend.agent.prompts import CONSULTANT, SUMMARY
from backend.api.db_repository import DBRepository
from backend.app import app


class ChatModel:
    def generate(self, prompt, payload, history):
        if prompt == SUMMARY:
            raise TimeoutError("summary timeout")
        if prompt == CONSULTANT:
            return json.dumps({
                "status": "answered", "answer": "Можно обсудить систему учёта.",
                "source_ids": ["metering"], "offer_contact": True,
            })
        text = json.loads(payload)["message"]
        if text == "Жду ответа":
            raise DependencyTimeout()
        if text == "Отмените заявку":
            return '{"action":"cancel_lead"}'
        if text == "Иван Тестов, СНТ Пример":
            return '{"action":"collect_lead","phone":null,"fio":"Иван Тестов","company":"СНТ Пример"}'
        return '{"action":"consult","query":"Учёт в СНТ"}'


class ChatKnowledge:
    def retrieve(self, query):
        return ([{"id": "metering", "source": "docs/metering.md", "text": "Фрагмент о сборе показаний."}], 1.0)


class ChatAPITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        repo = DBRepository(str(Path(directory.name) / "chat.db"))
        patcher = patch.multiple(
            app.state, repo=repo, orchestrator=Orchestrator(ConsultantEngine(ChatModel(), ChatKnowledge()), repo),
            create=True,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.chat("Как наладить учёт?", "first")

    def chat(self, text, request_id, session_id=None, conversation_id="one"):
        response = self.client.post("/api/chat", json={
            "client_token": "tester", "request_id": request_id, "text": text,
            "session_id": session_id, "conversation_id": conversation_id,
        })
        if response.status_code == 200 and session_id is None:
            self.session_id = response.json()["session_id"]
        return response

    def post(self, path, **values):
        body = {"client_token": "tester", "session_id": self.session_id, **values}
        return self.client.post("/api/" + path, json=body)

    def test_review_requires_token_and_reset_requires_owner(self):
        owner = app.state.repo.owned_session("tester", self.session_id)
        routes = ("/api/review", "/api/admin/leads", "/api/admin/user/" + owner, "/api/debug/" + self.session_id)
        with patch.dict(os.environ, PROJECT_API_REVIEW_TOKEN=""):
            for route in routes:
                self.assertEqual(self.client.get(route).status_code, 401)
        with patch.dict(os.environ, PROJECT_API_REVIEW_TOKEN="test-review"):
            headers = {"Authorization": "Bearer test-review"}
            for route in routes:
                self.assertEqual(self.client.get(route, headers=headers).status_code, 200)
        self.assertEqual(self.client.post("/api/new-dialog", json={"session_id": self.session_id}).status_code, 422)
        self.assertEqual(self.post("new-dialog", client_token="another-client").status_code, 404)
        new_dialog = self.post("new-dialog").json()["session_id"]
        self.assertNotEqual(new_dialog, self.session_id)
        self.assertEqual(self.post("chat/history").json()["session"]["messages"][0]["text"], "Как наладить учёт?")

    def test_cancel_continue_and_preserve_partial_contacts(self):
        session = self.session_id
        first = self.chat("Как наладить учёт?", "first").json()
        self.assertEqual(first["debug"]["sources"][0]["excerpt"], "Фрагмент о сборе показаний.")
        self.assertNotIn("metering.md", first["answer"])
        self.assertEqual(self.chat("Хочу оставить заявку", "open", session).json()["action"]["type"], "open_lead_form")
        self.assertEqual(self.chat("Отмените заявку", "cancel", session).json()["action"]["type"], "lead_cancelled")
        stale = self.post("lead", request_id="stale", phone="+70001234567")
        self.assertEqual((stale.status_code, stale.json()["error"]["code"]), (409, "lead_not_requested"))
        self.assertEqual(self.chat("Продолжим про учёт?", "next", session).status_code, 200)
        self.assertEqual(self.chat("Хочу оставить заявку", "reopen", session).status_code, 200)
        self.assertEqual(self.chat("Иван Тестов, СНТ Пример", "contact", session).status_code, 200)
        saved = self.post("lead", request_id="save", phone="+70001234567")
        self.assertEqual(saved.json()["status"], "created")
        lead = app.state.repo.get_leads()[0]
        self.assertEqual((lead["fio"], lead["company"], lead["phone"]), ("Иван Тестов", "СНТ Пример", "+70001234567"))

    def test_conflicting_retry_and_timeout_have_distinct_statuses(self):
        first_session = self.session_id
        other = self.chat("Другой диалог", "other", conversation_id="two").json()["session_id"]
        for response in (
            self.chat("Как наладить учёт?", "first", other),
            self.chat("Как наладить учёт?", "first", conversation_id="two"),
            self.chat("Другой текст", "first", first_session),
        ):
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, "request_id_conflict"))
        timeout = self.chat("Жду ответа", "slow", first_session)
        self.assertEqual((timeout.status_code, timeout.json()["error"]["code"]), (504, "consultant_timeout"))
