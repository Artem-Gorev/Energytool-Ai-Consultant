import tempfile
import unittest
from pathlib import Path

from backend.agent.models import Contacts, DialogState, LeadCard, LeadSummary, RequestConflict, TurnResult
from backend.api.db_repository import DBRepository


class ChatPersistenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = str(Path(directory.name) / "chat.sqlite")
        self.repo = DBRepository(self.path)
        self.user = self.repo.get_or_create_user("browser")
        self.session = self.repo.create_session(self.user, "conversation")
        self.form = TurnResult("Введите телефон", DialogState(draft=Contacts()))

    def test_retried_chat_survives_restart_and_deleted_chat_stays_deleted(self):
        response = self.repo.save_turn(self.session, self.user, "Заявка", self.form, 12, "first")
        self.assertEqual(response["action"], {"type": "open_lead_form"})
        restored = DBRepository(self.path)
        self.assertEqual(restored.create_session(self.user, "conversation"), self.session)
        self.assertEqual(restored.save_turn(self.session, self.user, "Заявка", self.form, 99, "first"), response)
        self.assertEqual(len(restored.chat_messages(self.session)), 2)
        with self.assertRaises(LookupError):
            restored.delete_session("other-browser", self.session)
        for _ in range(2):
            restored.delete_session("browser", self.session)
        self.assertEqual(restored.list_sessions("browser"), [])
        self.assertEqual(len(restored.chat_messages(self.session)), 2)
        with self.assertRaises(LookupError):
            restored.get_chat_response(self.user, "first")

    def test_cancel_retry_preserves_new_form_and_form_and_chat_share_one_lead(self):
        self.repo.save_turn(self.session, self.user, "Заявка", self.form, 5, "first")
        self.assertEqual(self.repo.resolve_lead(self.user, self.session, "cancel", None), {"status": "cancelled"})
        self.repo.save_turn(self.session, self.user, "Попробую снова", self.form, 5, "second")
        self.assertEqual(self.repo.resolve_lead(self.user, self.session, "cancel", None), {"status": "cancelled"})
        self.assertIsNotNone(self.repo.get_dialog_state(self.session).draft)

        card = LeadCard("card", self.session, Contacts("+70001234567"), LeadSummary("Запрос", (), (), ()))
        lead = self.repo.resolve_lead(self.user, self.session, "submit", card)
        self.assertEqual(self.repo.resolve_lead(self.user, self.session, "submit", card), lead)
        self.assertEqual(self.repo.resolve_lead(self.user, self.session, "cancel-after", None), lead)
        chat = self.repo.save_turn(
            self.session, self.user, "+70001234567", TurnResult("Контакт получен", DialogState(), lead=card), 7,
        )
        self.assertEqual(chat["action"], {"type": "lead_created", "lead_id": lead["lead_id"]})
        self.assertEqual(len(self.repo.get_leads()), 1)

    def test_chat_retry_must_match_text_and_dialog(self):
        response = self.repo.save_turn(self.session, self.user, "Заявка", self.form, 5, "first")
        other_session = self.repo.create_session(self.user, "other")
        self.assertEqual(self.repo.get_chat_response(
            self.user, "first", text="Заявка", conversation_id="conversation",
        ), response)
        for arguments in (
            {"session_id": other_session, "text": "Заявка"},
            {"conversation_id": "other", "text": "Заявка"},
            {"session_id": self.session, "text": "Другой вопрос"},
        ):
            with self.subTest(arguments=arguments), self.assertRaises(RequestConflict):
                self.repo.get_chat_response(self.user, "first", **arguments)
        with self.assertRaises(RequestConflict):
            self.repo.save_turn(other_session, self.user, "Заявка", self.form, 5, "first")
        self.assertFalse(self.repo.chat_messages(other_session))
