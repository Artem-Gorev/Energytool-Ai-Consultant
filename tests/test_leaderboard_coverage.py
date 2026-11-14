import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from backend.core.leaderboard import LeaderboardConsultant
from backend.core.proxy import EmptyCompletion, TruncatedCompletion
from backend.rag.retriever import HybridRetriever


def chunk(identifier, source, heading, text):
    return {
        "doc_id": identifier,
        "source": source,
        "heading": heading,
        "title": heading.split(" / ")[0],
        "text": text,
    }


class LeaderboardCoverageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        path = root / "chunks.json"
        path.write_text(json.dumps({"corpus_hash": "test", "chunks": [
            chunk("assessment", "00-reference/03-calculation-and-requests.md",
                  "Расчёт / Для платформы учёта", "Схема сбора, количество и тип приборов."),
            chunk("solar", "20-products/23-solar.md", "Солнечные станции / Как считается эффект",
                  "По индикативной цене 7–9 лет, после проработки обычно 4–6 лет."),
            chunk("market", "20-products/21-orem.md", "ОРЭМ / Порог доступа",
                  "Прямой выход на оптовый рынок возможен от 20 МВт присоединённой мощности."),
        ]}), encoding="utf-8")
        self.retriever = HybridRetriever(root, chunks_path=path)
        self.generate = Mock(return_value="Ответ.")
        self.engine = LeaderboardConsultant(self.retriever, self.generate, 4)

    def test_assessment_uses_product_from_history(self):
        trace = {}
        self.engine.answer([
            {"role": "user", "content": "Нужен автоматический учёт на наших складах."},
            {"role": "assistant", "content": "Можно подготовить оценку."},
            {"role": "user", "content": "Что понадобится для оценки?"},
        ], trace=trace)
        self.assertEqual(trace["sources"][0]["id"], "assessment")

    def test_new_topic_excludes_old_product_from_search_query(self):
        captured = Mock(wraps=self.retriever.search)
        self.retriever.search = captured
        self.engine.answer([
            {"role": "user", "content": "Обсуждаем солнечную электростанцию."},
            {"role": "user", "content": "Теперь другой вопрос. Можем выйти на оптовый рынок напрямую?"},
        ])
        query = captured.call_args.args[0]
        self.assertNotIn("солнечную электростанцию", query)
        self.assertEqual(captured.call_args.kwargs["preferred_source"], "21-orem.md")

    def test_generation_recovers_once_using_the_same_evidence(self):
        for error in (EmptyCompletion, TruncatedCompletion):
            with self.subTest(error=error):
                self.generate.reset_mock()
                self.generate.side_effect = [error("Test failure"), "Короткий ответ."]
                trace = {}
                self.assertEqual(self.engine.answer([
                    {"role": "user", "content": "За сколько окупается СЭС?"},
                ], trace=trace), "Короткий ответ.")
                self.assertEqual(self.generate.call_count, 2)
                first, second = [call.args[0] for call in self.generate.call_args_list]
                self.assertEqual(first[-1], second[-1])
                self.assertEqual(trace["generation_retry"], error.__name__)
