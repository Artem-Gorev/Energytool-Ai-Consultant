import argparse
import json
import math
from pathlib import Path
from typing import Callable
import logging

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from backend.core.engine import CoreEngine, query_from_history
from backend.core.proxy import ModelProxy
from backend.rag.embeddings import BgeEmbedder
from backend.rag.reranker import QwenReranker
from backend.rag.retriever import HybridRetriever, format_passage

ROOT = Path(__file__).resolve().parents[1]
CASES_DIR = ROOT / "data/evaluation"
CALIBRATION_IDS = {"q01", "q03", "q08", "q13", "q18", "q24", "q25", "q26", "q27", "q28"}
HARD_PAIRS = {
    "q01": ("e39222dc2c537f95", "314d3057b7444ab6"),
    "q03": ("e494aa0527aa1c23", "74aa777e70c33203"),
    "q13": ("7189da09bd33c4a1", "3d5381797f844233"),
}


class LocalGenerator:
    def __init__(self, model: str, device: str, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[EVAL]: LocalGenerator initialized")
        self.tokenizer = AutoTokenizer.from_pretrained(model)
        self.model = AutoModelForCausalLM.from_pretrained(model, dtype=torch.float32).to(device).eval()

    @torch.inference_mode()
    def __call__(self, messages: list[dict]) -> str:
        self.logger.debug("[EVAL]: __call__")
        inputs = self.tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, return_tensors="pt", return_dict=True,
        ).to(self.model.device)
        tokens = self.model.generate(**inputs, max_new_tokens=120, do_sample=False)
        return self.tokenizer.decode(tokens[0, inputs.input_ids.shape[1]:], skip_special_tokens=True).strip()


def load_cases(path: Path) -> list[dict]:
    logging.getLogger(__name__).debug("[EVAL]: load_cases")
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def messages_for(case: dict) -> list[dict]:
    logging.getLogger(__name__).debug("[EVAL]: messages_for")
    return [*case.get("history", []), {"role": "user", "content": case["question"]}]


class RagEvaluator:
    def __init__(self, cases: list[dict], holdout: list[dict], logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[EVAL]: RagEvaluator initialized")
        self.cases = cases
        self.holdout = holdout
        embedder = BgeEmbedder()
        queries = list(dict.fromkeys(query_from_history(messages_for(case)) for case in [*cases, *holdout]))
        vectors = dict(zip(queries, embedder.encode(queries, batch_size=8), strict=True))
        self.retriever = HybridRetriever(
            ROOT / "data/index",
            chunks_path=ROOT / "data/processed/chunks.json",
            embedding_model="BAAI/bge-m3",
            encode_query=vectors.__getitem__,
        )

    def answers(self, generate: Callable[[list[dict]], str]) -> None:
        self.logger.debug("[EVAL]: answers")
        engine = CoreEngine(self.retriever, generate)
        for case in self.cases:
            if case["expected_doc_ids"]:
                continue
            result = engine.answer(messages_for(case))
            docs = result["debug_info"]["retrieved_documents"]
            sources = [{key: doc[key] for key in ("doc_id", "source", "heading", "text")} for doc in docs]
            print(json.dumps({
                "id": case["id"],
                "question": case["question"],
                "query": result["debug_info"]["rewritten_query"],
                "low_confidence": result["debug_info"]["low_confidence"],
                "answer": result["reply_text"],
                "sources": sources,
            }, ensure_ascii=False), flush=True)

    def rerank(self, reranker: Callable[[str, list[str]], list[float]]) -> None:
        self.logger.debug("[EVAL]: rerank")
        chunks = {chunk["doc_id"]: chunk for chunk in self.retriever.chunks}
        cases = {case["id"]: case for case in self.cases}
        for case_id, ids in HARD_PAIRS.items():
            query = query_from_history(messages_for(cases[case_id]))
            support, related = reranker(query, [format_passage(chunks[doc_id]) for doc_id in ids])
            print(f"{case_id} support[{ids[0]}]={support:.4f} related[{ids[1]}]={related:.4f}", flush=True)

        self.retriever.reranker = reranker
        calibration = self.score([cases[case_id] for case_id in sorted(CALIBRATION_IDS)])
        thresholds = sorted({row["score"] for row in calibration if row["score"] is not None})
        if not thresholds or not all(math.isfinite(score) for score in thresholds):
            raise ValueError("Calibration requires finite reranker scores")
        thresholds.append(math.nextafter(thresholds[-1], math.inf))
        threshold = min(
            thresholds, key=lambda value: (sum(self.errors(calibration, value)), value),
        )
        print(f"Calibration threshold={threshold:.6f}", flush=True)
        self.report("calibration", calibration, threshold)
        self.report("holdout", self.score(self.holdout), threshold)

    def score(self, cases: list[dict]) -> list[dict]:
        self.logger.debug("[EVAL]: score")
        rows = []
        for case in cases:
            result = self.retriever.search(query_from_history(messages_for(case)))
            expected = set(case["expected_doc_ids"])
            found = {doc["doc_id"] for doc in result["documents"]}
            row = {
                "id": case["id"],
                "score": result["confidence_score"],
                "answerable": bool(expected),
                "support_in_top4": bool(expected & found),
            }
            print(json.dumps(row), flush=True)
            rows.append(row)
        return rows

    @staticmethod
    def errors(rows: list[dict], threshold: float) -> tuple[int, int]:
        logging.getLogger(__name__).debug("[EVAL]: errors")
        unsupported_accepts = false_refusals = 0
        for row in rows:
            accepted = row["score"] is not None and row["score"] >= threshold
            unsupported_accepts += accepted and not row["support_in_top4"]
            false_refusals += row["answerable"] and not accepted
        return unsupported_accepts, false_refusals

    def report(self, name: str, rows: list[dict], threshold: float) -> None:
        self.logger.debug("[EVAL]: report")
        unsupported, refused = self.errors(rows, threshold)
        print(f"{name}: {len(rows)} cases, unsupported accepts={unsupported}, false refusals={refused}", flush=True)


def main() -> None:
    logging.getLogger(__name__).debug("[EVAL]: main")
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--answers", action="store_true")
    mode.add_argument("--reranker")
    mode.add_argument("--api-reranker", metavar="MODEL")
    parser.add_argument("--local-generator")
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()
    proxy = ModelProxy()
    if args.answers and not args.local_generator and not all((proxy.base_url, proxy.api_key, proxy.model)):
        parser.error("Configure the model proxy or provide --local-generator")
    if args.api_reranker and not all((proxy.base_url, proxy.api_key)):
        parser.error("Configure the model proxy URL and key for --api-reranker")
    evaluator = RagEvaluator(
        load_cases(CASES_DIR / "retrieval_cases.jsonl"),
        load_cases(CASES_DIR / "retrieval_holdout.jsonl") if args.reranker or args.api_reranker else [],
    )
    if args.api_reranker:
        evaluator.rerank(lambda query, documents: proxy.rerank(args.api_reranker, query, documents))
    elif args.reranker:
        evaluator.rerank(QwenReranker(args.reranker, device=args.device))
    else:
        generate = LocalGenerator(args.local_generator, args.device) if args.local_generator else proxy.generate
        evaluator.answers(generate)


if __name__ == "__main__":
    main()
