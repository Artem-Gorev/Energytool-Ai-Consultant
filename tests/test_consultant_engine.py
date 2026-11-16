import json
import logging
import unittest
from collections import deque

from backend.agent import ConsultantEngine, DialogState, TurnInput
from backend.agent.models import DependencyError


CHUNK = {"id": 1, "text": "Тестовый фрагмент об учёте для СНТ.", "source": "snt.md"}
ANSWER = {
    "status": "answered",
    "answer": "Для вашего СНТ можно рассмотреть систему учёта.",
    "source_ids": ["1", "missing", "1"],
    "offer_contact": True,
}
SUMMARY_DATA = {
    "need": "Наладить учёт в СНТ",
    "details": ["У клиента уже есть счётчики"],
    "recommendations": ["Рассмотреть систему учёта"],
    "open_questions": ["Инженеру уточнить совместимость"],
}


class StubLLM:
    def __init__(self, *responses):
        self.responses = deque(responses)
        self.calls = []

    def generate(self, system_prompt, user_prompt, history=None):
        self.calls.append((json.loads(user_prompt), history))
        response = self.responses.popleft()
        if isinstance(response, Exception):
            raise response
        return json.dumps(response, ensure_ascii=False) if isinstance(response, dict) else response


class StubRetriever:
    def __init__(self, chunks=(CHUNK,), error=None):
        self.chunks = list(chunks)
        self.error = error
        self.queries = []

    def retrieve(self, query):
        self.queries.append(query)
        if self.error:
            raise self.error
        return self.chunks, 0.9


def contact(action="collect_lead", phone=None, fio=None, company=None):
    return dict(action=action, phone=phone, fio=fio, company=company)


class ConsultantEngineTests(unittest.TestCase):
    def engine(self, *responses, retriever=None):
        llm = StubLLM(*responses)
        logger = logging.Logger("test", level=logging.CRITICAL)
        return ConsultantEngine(
            llm, retriever or StubRetriever(), knowledge_rules="Тестовое правило", logger=logger
        )

    def test_clarification_then_contextual_consultation_and_assent(self):
        reply = "Для какого объекта нужен учёт?"
        engine = self.engine(
            {"action": "clarify", "reply": reply},
            {"action": "consult", "query": "Учёт для СНТ"},
            "<think>секретные слова</think>" + json.dumps(ANSWER, ensure_ascii=False),
        )
        first = engine.process(TurnInput("s", "1", "Хотим наладить учёт"))
        history = (
            {"role": "user", "content": "Хотим наладить учёт"},
            {"role": "assistant", "content": first.text},
        )
        second = engine.process(TurnInput("s", "2", "СНТ", history, first.state))
        self.assertEqual(first.text, reply)
        self.assertEqual(engine.retriever.queries, ["Учёт для СНТ"])
        self.assertIn(ANSWER["answer"], second.text)
        self.assertIn("специалист", second.text)
        self.assertTrue(second.state.lead_offered)
        self.assertEqual(second.word_count, len(second.text.split()))
        self.assertEqual([(s.chunk_id, s.document) for s in second.sources], [(1, "snt.md")])
        self.assertEqual(engine.llm.calls[-1][0]["rules"], "Тестовое правило")
        self.assertEqual(engine.llm.calls[-1][0]["question"], "СНТ")
        self.assertEqual(engine.llm.calls[-1][1], list(history))
        third = engine.process(TurnInput("s", "3", "Да.", state=second.state))
        self.assertIn("номер телефона", third.text)
        self.assertIsNotNone(third.state.draft)
        self.assertEqual(len(engine.llm.calls), 3)

    def test_yes_to_equipment_question_continues_consultation(self):
        engine = self.engine({"action": "consult", "query": "У клиента есть счётчики"}, ANSWER)
        history = ({"role": "assistant", "content": "У вас уже есть счётчики?"},)
        result = engine.process(TurnInput("s", "1", "Да", history))
        self.assertEqual(engine.llm.calls[0][0]["message"], "Да")
        self.assertIsNone(result.state.draft)
        self.assertIsNone(result.lead)
        self.assertEqual(engine.retriever.queries, ["У клиента есть счётчики"])

    def test_empty_search_and_failed_search_are_distinct(self):
        route = {"action": "consult", "query": "Цена"}
        empty = self.engine(route, retriever=StubRetriever(chunks=[]))
        self.assertTrue(empty.process(TurnInput("s", "1", "Сколько стоит?")).state.lead_offered)
        broken = self.engine(route, retriever=StubRetriever(error=DependencyError("search down")))
        result = broken.process(TurnInput("s", "1", "Сколько стоит?"))
        self.assertIn("временная ошибка", result.text)
        self.assertEqual(result.state, DialogState())

    def test_partial_answer_and_unavailable_answer(self):
        route = {"action": "consult", "query": "Тариф и цена"}
        partial = {**ANSWER, "answer": "Есть решение для учёта. Данных о цене нет.", "offer_contact": False}
        unavailable = dict(status="unavailable", answer="В базе нет цены.", source_ids=[], offer_contact=False)
        engine = self.engine(route, partial, route, unavailable)
        self.assertEqual(engine.process(TurnInput("s", "1", "Что есть и по какой цене?")).text, partial["answer"])
        result = engine.process(TurnInput("s", "2", "А цена?"))
        self.assertIn(unavailable["answer"], result.text)
        self.assertTrue(result.state.lead_offered)

    def test_contacts_in_parts_and_repeat_have_one_card_identity(self):
        raw_phone = "+7 (000) 123-45-67"
        engine = self.engine(
            contact("start_lead"), contact(company="СНТ Пример"),
            contact(phone="123"), contact(phone=raw_phone),
            "<think>скрыто</think>" + json.dumps(SUMMARY_DATA),
            contact(phone=raw_phone), SUMMARY_DATA,
        )
        opened = engine.process(TurnInput("s", "1", "Хочу оставить заявку"))
        partial = engine.process(TurnInput("s", "2", "СНТ Пример", state=opened.state))
        invalid = engine.process(TurnInput("s", "3", "123", state=partial.state))
        self.assertEqual(invalid.state.draft.company, "СНТ Пример")
        self.assertIn("Проверьте номер", invalid.text)
        phone_turn = TurnInput("s", "4", raw_phone, state=invalid.state)
        completed = engine.process(phone_turn)
        repeated = engine.process(phone_turn)
        self.assertIn("Контакт получен", completed.text)
        self.assertIsNone(completed.state.draft)
        self.assertEqual(completed.lead.id, repeated.lead.id)
        self.assertEqual(completed.lead.contacts.phone, "+70001234567")
        self.assertEqual(completed.lead.contacts.company, "СНТ Пример")
        self.assertIsNone(completed.lead.contacts.fio)
        self.assertEqual(completed.lead.summary.need, SUMMARY_DATA["need"])

    def test_phone_only_and_fallback_summary_after_topic_change(self):
        phone = "+7 000 123-45-67"
        engine = self.engine(
            {"action": "consult", "query": "Тарифы для магазина"}, ANSWER,
            {"action": "consult", "query": "Учёт в СНТ со своими счётчиками"}, ANSWER,
            contact("start_lead", phone=phone), DependencyError("summary down"),
        )
        previous = engine.process(TurnInput("s", "1", "Что с тарифами в магазине?"))
        changed = engine.process(TurnInput("s", "2", "В СНТ уже есть свои счётчики", state=previous.state))
        result = engine.process(TurnInput("s", "3", f"Позвоните мне {phone}", state=changed.state))
        self.assertEqual(engine.llm.calls[-1][0]["latest_message"], f"Позвоните мне {phone}")
        self.assertEqual(result.lead.summary.need, "Учёт в СНТ со своими счётчиками")
        self.assertEqual(result.lead.summary.details, ("В СНТ уже есть свои счётчики",))
        self.assertIsNone(result.lead.contacts.fio)
        self.assertIsNone(result.lead.contacts.company)

    def test_invalid_model_output_cannot_advance_state_or_leak_reasoning(self):
        engine = self.engine(
            "<think>private",
            contact(phone="+70001234567"),
            {"action": "clarify", "reply": "до <think>скрыто</think> после"},
            r'{"action":"clarify","reply":"\u003cthink>private"}',
        )
        for number in range(4):
            with self.subTest(number=number):
                result = engine.process(TurnInput("s", str(number), "Что можно сделать?"))
                self.assertIn("временная ошибка", result.text)
                self.assertEqual(result.state, DialogState())
                self.assertIsNone(result.lead)

    def test_draft_isolated_and_can_be_cancelled(self):
        engine = self.engine(contact("start_lead", fio="Иван"),
                             contact(phone="+70001234567"), {"action": "cancel_lead"})
        opened = engine.process(TurnInput("a", "1", "Оформите заявку, я Иван"))
        other = engine.process(TurnInput("b", "1", "+70001234567"))
        cancelled = engine.process(TurnInput("a", "2", "Передумал", state=opened.state))
        self.assertEqual(opened.state.draft.fio, "Иван")
        self.assertEqual(other.state, DialogState())
        self.assertIsNone(other.lead)
        self.assertIsNone(cancelled.state.draft)
        self.assertIsNone(cancelled.lead)

    def test_contact_must_be_in_current_message(self):
        engine = self.engine(contact("start_lead", phone="+70001234567"))
        result = engine.process(TurnInput("s", "1", "Позвоните мне"))
        self.assertIn("временная ошибка", result.text)
        self.assertIsNone(result.lead)

    def test_filename_cannot_leak_in_answer(self):
        for answer in ("Посмотрите документ SNT.MD.", "[Подробности](https://example.test/other/SNT%2Emd)"):
            with self.subTest(answer=answer):
                engine = self.engine({"action": "consult", "query": "Учёт в СНТ"}, {**ANSWER, "answer": answer})
                result = engine.process(TurnInput("s", "1", "Как наладить учёт?"))
                self.assertEqual(result.text, "Возникла временная ошибка. Пожалуйста, попробуйте ещё раз.")

    def test_summary_uses_topic_from_clarification_and_accepts_normalized_phone(self):
        engine = self.engine(
            {"action": "consult", "query": "Потери"}, ANSWER,
            {"action": "clarify", "reply": "Сколько участков?", "need": "Наладить учёт в СНТ"},
            contact("start_lead", phone="+79001234567"), TimeoutError(),
        )
        previous = engine.process(TurnInput("s", "1", "Как найти потери?"))
        changed = engine.process(TurnInput("s", "2", "Как организовать учёт в СНТ?", state=previous.state))
        saved = engine.process(TurnInput("s", "3", "Позвоните по 8 (900) 123-45-67.", state=changed.state))
        self.assertEqual(saved.lead.summary.need, "Наладить учёт в СНТ")
        self.assertEqual(saved.lead.contacts.phone, "+79001234567")
        self.assertEqual(saved.lead.summary.recommendations, ())


if __name__ == "__main__":
    unittest.main()
