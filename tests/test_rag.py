import json
import tempfile
import unittest
from pathlib import Path

from backend.core.engine import CoreEngine, query_from_history
from backend.rag.chunker import build_chunks, corpus_hash
from backend.rag.retriever import HybridRetriever
from backend.rag.rag import RAGService


ROOT = Path(__file__).resolve().parents[1]


class DialogueQueryTests(unittest.TestCase):
    def setUp(self):
        self.previous = "Подбираем солнечную станцию для склада."
        self.history = [
            {"role": "user", "content": self.previous},
            {"role": "assistant", "content": "Уточните, что вас интересует."},
        ]

    def test_short_follow_up_uses_previous_topic(self):
        question = "А сколько это стоит?"
        self.assertEqual(
            query_from_history([*self.history, {"role": "user", "content": question}]),
            f"{self.previous}\n{question}",
        )

    def test_short_new_topic_uses_only_current_question(self):
        for question in ("Что такое ОРЭМ?", "А что такое ОРЭМ?", "Какой лимит запросов к API в секунду?"):
            with self.subTest(question=question):
                self.assertEqual(
                    query_from_history([*self.history, {"role": "user", "content": question}]),
                    question,
                )


class KnowledgeBaseTests(unittest.TestCase):
    def setUp(self):
        if not (ROOT / "data/raw/knowledge-base").exists():
            self.skipTest("private data/raw/knowledge-base directory is not present")

    def test_every_chunk_has_traceable_source_and_product(self):
        chunks = build_chunks(ROOT / "data/raw/knowledge-base")
        self.assertGreater(len(chunks), 100)
        self.assertEqual(len({c["doc_id"] for c in chunks}), len(chunks))
        self.assertTrue(all(c["source"] and c["heading"] and c["text"] for c in chunks))
        self.assertTrue(any(c["product"] == "metering_platform" for c in chunks))
        self.assertTrue(any("snt" in c["segments"] for c in chunks))

    def test_retrieval_and_independent_calls(self):
        root = ROOT / "data/raw/knowledge-base"
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            chunks_path = folder / "chunks.json"
            chunks_path.write_text(json.dumps({"corpus_hash": corpus_hash(
                root), "chunks": build_chunks(root)}, ensure_ascii=False), encoding="utf-8")
            retriever = HybridRetriever(folder, chunks_path=chunks_path)
            answer = retriever.search("Продаёт ли МТС электроэнергию?")
            self.assertIn("26-general.md", answer["documents"][0]["source"])
            generated = []

            def fake_llm(messages):
                generated.append(messages)
                return "Нет, МТС не продаёт электроэнергию."
            engine = CoreEngine(retriever, fake_llm)
            first = engine.answer([{"role": "user", "content": "Продаёт ли МТС электроэнергию?"}])
            second = engine.answer([{"role": "user", "content": "Как настроить счётчик?"}])
            self.assertEqual(first["reply_text"], "Нет, МТС не продаёт электроэнергию.")
            self.assertEqual(second["debug_info"]["retrieval_mode"], "out_of_scope")
            self.assertEqual(len(generated), 1)


class PortablePipelineTests(unittest.TestCase):
    def test_parser_and_retriever_without_private_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "raw"
            product = root / "20-products" / "22-askue.md"
            product.parent.mkdir(parents=True)
            product.write_text(
                "# Платформа учёта\n\n## Для СНТ\n\nПлатформа собирает показания приборов учёта в СНТ.\n", encoding="utf-8")
            chunks = build_chunks(root)
            self.assertEqual(chunks[0]["product"], "metering_platform")
            self.assertIn("snt", chunks[0]["segments"])
            processed = Path(temporary) / "chunks.json"
            processed.write_text(json.dumps({"corpus_hash": corpus_hash(
                root), "chunks": chunks}, ensure_ascii=False), encoding="utf-8")
            result = HybridRetriever(Path(temporary) / "index", chunks_path=processed).search("СНТ показания приборов")
            self.assertEqual(result["documents"][0]["source"], "20-products/22-askue.md")
            fallback = RAGService(HybridRetriever(Path(temporary) / "index", chunks_path=processed), top_k=4)
            self.assertTrue(fallback.retrieve("СНТ показания приборов")[0])
            self.assertEqual(fallback.retrieve("Есть ли MQTT 5.0 в платформе учёта?")[0], [])
            self.assertEqual(fallback.retrieve("Какого цвета планета Нептун?")[0], [])

            calls = []

            def rerank(query, passages):
                calls.extend(passages)
                return [0.2] * len(passages)

            retriever = HybridRetriever(
                Path(temporary) / "index",
                chunks_path=processed,
                reranker=rerank,
                rerank_threshold=0.5,
            )
            result = retriever.search("СНТ показания приборов")
            self.assertEqual(calls, [f"{chunks[0]['heading']}\n{chunks[0]['text']}"])
            self.assertTrue(result["low_confidence"])


if __name__ == "__main__":
    unittest.main()
