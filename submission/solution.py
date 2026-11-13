from __future__ import annotations

import csv
import json
import math
import os
import re
import sys
import tempfile
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
if (SCRIPT_DIR.parent / "backend").is_dir():
    sys.path.insert(0, str(SCRIPT_DIR.parent))

from backend.core.engine import CoreEngine
from backend.core.proxy import ModelProxy
from backend.rag.chunker import MarkdownChunker, corpus_hash
from backend.rag.retriever import HybridRetriever


TURN = re.compile(
    r"^[ \t]*(пользователь|клиент|user|ассистент|консультант|бот|assistant)[ \t]*:[ \t]*",
    re.IGNORECASE | re.MULTILINE,
)
USER_LABELS = {"пользователь", "клиент", "user"}


def question_messages(question: str) -> list[dict]:
    turns = list(TURN.finditer(question))
    if not turns or question[:turns[0].start()].strip() or turns[-1][1].lower() not in USER_LABELS:
        return [{"role": "user", "content": question}]
    messages = []
    for index, turn in enumerate(turns):
        end = turns[index + 1].start() if index + 1 < len(turns) else len(question)
        role = "user" if turn[1].lower() in USER_LABELS else "assistant"
        messages.append({"role": role, "content": question[turn.end():end].strip()})
    return messages


class Submission:
    def __init__(self, proxy: ModelProxy):
        self.proxy = proxy
        self.data_dir = Path(os.getenv("DATA_DIR") or "data")
        self.embedding_model = os.getenv("EMB_MODEL") or "BAAI/bge-m3"
        self.top_k = max(1, int(os.getenv("TOP_K") or 4))
        self.workers = min(8, max(1, int(os.getenv("MAX_WORKERS") or 1)))
        self.reranker_model = (os.getenv("RERANKER_MODEL") or "").strip()
        self.reranker_top_n = max(1, int(os.getenv("RERANKER_TOP_N") or 12))
        threshold = os.getenv("RERANK_THRESHOLD")
        self.rerank_threshold = float(threshold) if threshold else None
        if self.rerank_threshold is not None and not math.isfinite(self.rerank_threshold):
            raise ValueError("RERANK_THRESHOLD must be finite")

    def _rerank(self, query: str, documents: list[str]) -> list[float] | None:
        try:
            return self.proxy.rerank(self.reranker_model, query, documents)
        except urllib.error.HTTPError as error:
            print(f"Reranker HTTP {error.code}; keeping retrieval order.", file=sys.stderr)
        except (urllib.error.URLError, TimeoutError, ValueError):
            print("Reranker unavailable; keeping retrieval order.", file=sys.stderr)
        return None

    def _load_chunks(self, workspace: Path) -> dict:
        source = workspace / "knowledge-base"
        source.mkdir()
        with ZipFile(self.data_dir / "knowledge-base.zip") as archive:
            for member in archive.infolist():
                relative = Path(member.filename)
                if relative.suffix.lower() != ".md" or member.is_dir():
                    continue
                if relative.is_absolute() or any(part.startswith(".") or part == "__MACOSX" for part in relative.parts):
                    continue
                archive.extract(member, source)
        entries = list(source.iterdir())
        if len(entries) == 1 and entries[0].is_dir():
            source = entries[0]
        return {"corpus_hash": corpus_hash(source), "chunks": MarkdownChunker().build_chunks(source)}

    def _encode(self, texts: list[str]) -> np.ndarray:
        vectors = np.asarray(self.proxy.embed(self.embedding_model, texts), dtype=np.float32)
        if vectors.ndim != 2 or vectors.shape[0] != len(texts):
            raise ValueError("Invalid embedding matrix returned by proxy")
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if not np.isfinite(vectors).all() or not np.isfinite(norms).all() or (norms == 0).any():
            raise ValueError("Invalid embedding values returned by proxy")
        return vectors / norms

    def _encode_query(self, query: str) -> np.ndarray:
        return self._encode([query])[0]

    def _build_index(self, workspace: Path, payload: dict) -> None:
        chunks = payload["chunks"]
        texts = [f"{chunk['title']} / {chunk['heading']}\n{chunk['text']}" for chunk in chunks]
        vectors = np.concatenate([self._encode(texts[start:start + 32]) for start in range(0, len(texts), 32)])
        np.save(workspace / "bge-m3.npy", vectors)
        meta = {"model": self.embedding_model, "corpus_hash": payload["corpus_hash"], "count": len(chunks), "dimension": vectors.shape[1]}
        (workspace / "dense-meta.json").write_text(json.dumps(meta), encoding="utf-8")

    def run(self) -> None:
        with (self.data_dir / "questions.csv").open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not {"id", "question"}.issubset(reader.fieldnames or []):
                raise ValueError("questions.csv must contain id and question")
            questions = [(row["id"], row["question"] or "") for row in reader]
        if any(not identifier or not identifier.strip() for identifier, _ in questions):
            raise ValueError("questions.csv contains a blank ID")
        if len({identifier for identifier, _ in questions}) != len(questions):
            raise ValueError("questions.csv contains duplicate IDs")

        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder)
            payload = self._load_chunks(workspace)
            chunks_path = workspace / "chunks.json"
            chunks_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            try:
                self._build_index(workspace, payload)
            except (urllib.error.URLError, TimeoutError, ValueError) as error:
                if isinstance(error, urllib.error.HTTPError) and error.code in {401, 403}:
                    raise
                print("Proxy embeddings unavailable; using BM25.", file=sys.stderr)
            retriever = HybridRetriever(
                workspace,
                chunks_path=chunks_path,
                embedding_model=self.embedding_model,
                encode_query=self._encode_query,
                reranker=self._rerank if self.reranker_model else None,
                rerank_top_n=self.reranker_top_n,
                rerank_threshold=self.rerank_threshold,
                cache_size=0 if self.workers > 1 else 256,
            )
            engine = CoreEngine(retriever, self.proxy.generate)
            with (
                Path("submission.csv").open("w", encoding="utf-8", newline="") as output,
                ThreadPoolExecutor(max_workers=self.workers) as executor,
            ):
                writer = csv.writer(output)
                writer.writerow(["id", "answer"])
                for row in executor.map(lambda case: self._answer(engine, case), questions):
                    writer.writerow(row)

    def _answer(self, engine: CoreEngine, case: tuple[str, str]) -> tuple[str, str]:
        identifier, question = case
        try:
            result = engine.answer(question_messages(question), top_k=self.top_k)
            answer = result["reply_text"].strip()[:10000].rstrip()
        except (urllib.error.URLError, TimeoutError) as error:
            if isinstance(error, urllib.error.HTTPError) and error.code in {401, 403}:
                raise
            answer = ""
        return identifier, answer or "Не удалось подготовить ответ. Уточните вопрос или обратитесь к специалисту."


if __name__ == "__main__":
    Submission(ModelProxy()).run()
