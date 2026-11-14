import argparse
import json
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from backend.core.engine import query_from_history
from backend.rag.embeddings import BgeEmbedder
from backend.rag.retriever import HybridRetriever


class RetrievalEvaluator:
    def __init__(self, retriever: HybridRetriever, top_k: int, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[EVAL]: RetrievalEvaluator initialized")
        self.retriever = retriever
        self.top_k = top_k
        self.known_ids = {chunk["doc_id"] for chunk in retriever.chunks}

    def run(self, cases_path: Path) -> None:
        self.logger.debug("[EVAL]: run")
        answerable = hits = unanswerable = refusals = 0
        with cases_path.open(encoding="utf-8") as cases:
            for line_number, line in enumerate(cases, 1):
                if not line.strip():
                    continue
                case = json.loads(line)
                expected_ids = case.get("expected_doc_ids")
                if not isinstance(expected_ids, list) or not all(isinstance(doc_id, str) for doc_id in expected_ids):
                    raise ValueError(f"{cases_path}:{line_number}: expected_doc_ids must be a list of chunk IDs")
                expected = set(expected_ids)
                unknown = expected - self.known_ids
                if unknown:
                    raise ValueError(f"{cases_path}:{line_number}: unknown chunk IDs: {sorted(unknown)}")

                question = case["question"]
                messages = [*case.get("history", []), {"role": "user", "content": question}]
                result = self.retriever.search(
                    query_from_history(messages),
                    limit=self.top_k,
                    candidates=max(12, self.top_k),
                )
                found = [document["doc_id"] for document in result["documents"]]
                if expected:
                    answerable += 1
                    matched = bool(expected.intersection(found))
                    hits += matched
                    status = "HIT" if matched else "MISS"
                    details = f"expected={sorted(expected)}"
                else:
                    unanswerable += 1
                    refused = result["low_confidence"]
                    refusals += refused
                    status = "REFUSAL" if refused else "FALSE_ACCEPT"
                    details = "no supporting chunk expected"
                category = case.get("category", "answerable" if expected else "unanswerable")
                print(f"{status} {case['id']} [{category}] {question} | {details} | found={found}")

        if answerable:
            print(f"Hit@{self.top_k} (answerable): {hits}/{answerable} = {hits / answerable:.1%}")
        if unanswerable:
            print(f"Refusal rate (unanswerable): {refusals}/{unanswerable} = {refusals / unanswerable:.1%}")
        if not answerable and not unanswerable:
            print("No cases")


def main() -> None:
    logging.getLogger(__name__).debug("[EVAL]: main")
    parser = argparse.ArgumentParser(description="Measure retrieval by chunk ID and check refusals")
    parser.add_argument(
        "cases",
        type=Path,
        nargs="?",
        default=PROJECT_ROOT / "data/evaluation/retrieval_cases.jsonl",
        help="JSONL with expected_doc_ids; use an empty list for questions without an answer",
    )
    parser.add_argument("--index-dir", type=Path, default=PROJECT_ROOT / "data/index")
    parser.add_argument("--chunks", type=Path, default=PROJECT_ROOT / "data/processed/chunks.json")
    parser.add_argument("--top-k", type=int, default=4)
    args = parser.parse_args()
    if args.top_k < 1:
        parser.error("--top-k must be positive")
    dense = (args.index_dir / "bge-m3.npy").exists()
    embedder = BgeEmbedder() if dense else None
    retriever = HybridRetriever(
        args.index_dir,
        chunks_path=args.chunks,
        embedding_model="BAAI/bge-m3" if dense else None,
        encode_query=(lambda query: embedder.encode([query])[0]) if dense else None,
    )
    print(f"Mode: {'hybrid' if dense else 'bm25'}")
    RetrievalEvaluator(retriever, args.top_k).run(args.cases)


if __name__ == "__main__":
    main()
