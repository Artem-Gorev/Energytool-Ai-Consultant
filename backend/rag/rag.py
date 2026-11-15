import logging
from backend.agent.models import KnowledgeChunk
from backend.rag.retriever import HybridRetriever
from backend.rag.evidence import EvidenceAssembler


class RAGService:
    def __init__(self, retriever: HybridRetriever, top_k: int, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[RAG]: RAGService.__init__")
        self.retriever = retriever
        self.top_k = top_k
        self.evidence = EvidenceAssembler(retriever.chunks)

    def retrieve(self, query: str) -> tuple[list[KnowledgeChunk], float]:
        self.logger.debug("[RAG]: RAGService.retrieve")
        found = self.retriever.search(query, limit=self.top_k, candidates=max(12, self.top_k))
        if found["low_confidence"]:
            return [], found["confidence_score"] or 0.0
        chunks: list[KnowledgeChunk] = [
            {
                "id": doc["doc_id"], "text": f"{doc['heading']}\n{doc['text']}", "source": doc["source"],
                "title": doc["title"], "section": doc["heading"],
            }
            for doc in self.evidence.assemble(found["documents"], query)
        ]
        return chunks, found["confidence_score"] or 0.0
