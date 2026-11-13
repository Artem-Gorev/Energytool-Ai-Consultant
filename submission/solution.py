from __future__ import annotations

import json
import os
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR if (SCRIPT_DIR / "backend").exists() else SCRIPT_DIR.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.core.engine import CoreEngine
from backend.rag.retriever import HybridRetriever
from backend.rag.reranker import load_qwen_reranker


def _messages(case: dict) -> list[dict]:
    if isinstance(case.get("messages"), list):
        return case["messages"]
    if isinstance(case.get("history"), list):
        history = case["history"]
    else:
        history = []
    question = case.get("question") or case.get("user_message")
    if question:
        history = [*history, {"role": "user", "content": question}]
    if not history:
        raise ValueError("Case must contain question, user_message, messages or history")
    return history


def main() -> None:
    reranker = load_qwen_reranker() if os.environ.get("ENABLE_RERANKER") == "1" else None
    threshold = os.environ.get("RERANK_THRESHOLD")
    index_dir = Path(os.environ.get("INDEX_DIR", str(PROJECT_ROOT / "data/index")))
    retriever = HybridRetriever(
        index_dir,
        chunks_path=os.environ.get("CHUNKS_PATH", str(PROJECT_ROOT / "data/processed/chunks.json")),
        embedding_model="BAAI/bge-m3" if (index_dir / "bge-m3.npy").exists() else None,
        reranker=reranker,
        rerank_threshold=float(threshold) if threshold is not None else None,
    )
    engine = CoreEngine(retriever)
    for line in sys.stdin:
        if not line.strip():
            continue
        case = json.loads(line)
        result = engine.answer(_messages(case))
        print(json.dumps({"answer": result["reply_text"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
