import logging

logger = logging.getLogger(__name__)


class EmbeddingUnavailableError(Exception):
    pass


class EmbeddingService:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name)

    def encode(self, text: str) -> list[float]:
        try:
            vector = self.model.encode(text, normalize_embeddings=True)
            return vector.tolist()
        except Exception as exc:
            logger.exception("Embedding model failed to encode text.")
            raise EmbeddingUnavailableError("The embedding model is unavailable.") from exc
