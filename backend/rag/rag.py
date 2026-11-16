import logging
import re
from backend.agent.models import KnowledgeChunk
from backend.rag.retriever import HybridRetriever, expand_search_query
from backend.rag.evidence import EvidenceAssembler


TECHNICAL_TERM = re.compile(
    r"\b(?:mqtt|saml|sla|oauth2?|opc[ -]?ua)(?:\s+\d+(?:\.\d+)*)?\b|\biso[ -]?\d+(?::\d+)?",
    re.IGNORECASE,
)
MEASUREMENT_UNITS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"\b(?:децибел\w*|дб|dba?)\b",
    r"\b(?:мегабайт\w*|мбайт\w*|мб|mib|mb)\b",
    r"\b(?:м\s*/\s*с|метр\w*\s+в\s+секунд\w*)\b",
    r"\b(?:rps|запрос\w*[^?.!]{0,24}?(?:в|/)\s*секунд\w*)\b",
))


def _technical_terms(text: str) -> set[str]:
    return {re.sub(r"[ -]+", "", match.group().casefold()) for match in TECHNICAL_TERM.finditer(text)}


class RAGService:
    def __init__(self, retriever: HybridRetriever, top_k: int, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[RAG]: RAGService.__init__")
        self.retriever = retriever
        self.top_k = top_k
        self.evidence = EvidenceAssembler(retriever.chunks)

    def retrieve(self, query: str) -> tuple[list[KnowledgeChunk], float]:
        self.logger.debug("[RAG]: RAGService.retrieve")
        expanded = expand_search_query(query)
        found = self.retriever.search(
            query, limit=self.top_k, candidates=max(12, self.top_k),
            lexical_queries=((query, 1.0), (expanded, 0.5)) if expanded != query else (),
        )
        if found["low_confidence"]:
            return [], found["confidence_score"] or 0.0
        documents = self.evidence.assemble(found["documents"], query)
        if found["retrieval_mode"] == "bm25" and found["rerank_status"] != "applied":
            if not self.retriever.bm25.has_evidence(expanded, documents):
                return [], 0.0
        terms = _technical_terms(query)
        units = [unit for unit in MEASUREMENT_UNITS if unit.search(query)]
        if (terms or units) and not re.search(r"[?;]\s*\S|\bи\s+(?:сколько|как|можно|какие|что)\b", query, re.I):
            evidence_text = "\n".join(doc["text"] for doc in documents)
            if not terms.issubset(_technical_terms(evidence_text)) or any(
                not unit.search(evidence_text) for unit in units
            ):
                return [], 0.0
        chunks: list[KnowledgeChunk] = [
            {
                "id": doc["doc_id"], "text": f"{doc['heading']}\n{doc['text']}", "source": doc["source"],
                "title": doc["title"], "section": doc["heading"],
            }
            for doc in documents
        ]
        return chunks, found["confidence_score"] or 0.0
