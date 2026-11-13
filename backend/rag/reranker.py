from sentence_transformers import CrossEncoder


class QwenReranker:
    def __init__(self, model: str = "Qwen/Qwen3-Reranker-8B"):
        self.encoder = CrossEncoder(model)

    def __call__(self, query: str, texts: list[str]) -> list[float]:
        pairs = [(query, text) for text in texts]
        return self.encoder.predict(pairs).tolist()


def load_qwen_reranker(model: str = "Qwen/Qwen3-Reranker-8B") -> QwenReranker:
    return QwenReranker(model)
