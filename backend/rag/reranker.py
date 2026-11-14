import logging
from importlib import import_module


class QwenReranker:
    def __init__(self, model: str = "Qwen/Qwen3-Reranker-8B", *, device: str | None = None, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[RERANKER]: QwenReranker.__init__")
        self.encoder = import_module("sentence_transformers").CrossEncoder(model, device=device)

    def __call__(self, query: str, texts: list[str]) -> list[float]:
        self.logger.debug("[RERANKER]: QwenReranker.__call__")
        pairs = [(query, text) for text in texts]
        return self.encoder.predict(pairs).tolist()


def load_qwen_reranker(model: str = "Qwen/Qwen3-Reranker-8B") -> QwenReranker:
    logging.getLogger(__name__).debug("[RERANKER]: load_qwen_reranker")
    return QwenReranker(model)
