"""Dense (BGE) and sparse (BM25) encoders shared by the loader and search."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastembed import SparseEmbedding, SparseTextEmbedding, TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from huggingface_hub import snapshot_download
from huggingface_hub.utils import disable_progress_bars
from loguru import logger
from numpy.typing import NDArray
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from qdrant_client import models

QUERY_PREFIX = (  # BGE is asymmetric: queries only, never documents
    "Represent this sentence for searching relevant passages: "
)

# The Hugging Face commit each model loads from. fastembed alone takes the newest
# commit, which could change the vectors under an index built with an older one.
REVISIONS = {
    "BAAI/bge-small-en-v1.5": "aa8f8b060edb00e03bfdd08813a2949946c8ba55",
    "Qdrant/bm25": "22b8d2af71a76161e18dd432d2cee0eefa66e412",
    "Xenova/ms-marco-MiniLM-L-6-v2": "a09144355adeed5f58c8ed011d209bf8ee5a1fec",
}
HUB_FILES = [  # what fastembed fetches besides each model's own files
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "preprocessor_config.json",
]
Fastembed = type[TextEmbedding] | type[SparseTextEmbedding] | type[TextCrossEncoder]


def pinned(kind: Fastembed, model: str, cache_dir: str | None) -> str | None:
    """Download a model at its pinned commit and return the folder to load it from.

    Fetches only the files fastembed would, into the same cache. A model without a
    pin returns None, so fastembed loads the newest commit; that is logged.
    """
    revision = REVISIONS.get(model)
    if revision is None:
        logger.warning("{} has no pinned revision; loading the newest", model)
        return None
    disable_progress_bars()  # one bar per file otherwise, in JSON logs
    spec = next(m for m in kind.list_supported_models() if m["model"] == model)
    return snapshot_download(
        spec["sources"]["hf"],
        revision=revision,
        cache_dir=cache_dir,
        allow_patterns=[*HUB_FILES, spec["model_file"], *spec["additional_files"]],
    )


class EmbeddingSettings(BaseSettings):
    """Which models to load and where to cache them, from EMBED_* variables."""

    model_config = SettingsConfigDict(
        env_prefix="EMBED_",
        env_file=".env",
        env_file_encoding="utf-8",
        str_strip_whitespace=True,
        extra="ignore",
    )
    dense_model: str = Field(default="BAAI/bge-small-en-v1.5", min_length=1)
    sparse_model: str = Field(default="Qdrant/bm25", min_length=1)
    cache_dir: Path | None = None  # a volume in Docker so weights download once
    batch_size: int = Field(default=64, gt=0)


@dataclass(frozen=True)
class Encoded:
    """One text as a dense BGE vector and a sparse BM25 vector."""

    dense: list[float]
    sparse: models.SparseVector


class Encoder:
    """Load once per process; encoding is CPU-bound, so call it off the event loop."""

    def __init__(self, settings: EmbeddingSettings) -> None:
        """Load both models, downloading them to the cache the first time."""
        cache = str(settings.cache_dir) if settings.cache_dir else None
        self.dense_model = settings.dense_model
        self.dim = TextEmbedding.get_embedding_size(settings.dense_model)
        self.batch_size = settings.batch_size
        self._dense = TextEmbedding(
            settings.dense_model,
            cache_dir=cache,
            specific_model_path=pinned(TextEmbedding, settings.dense_model, cache),
        )
        self._sparse = SparseTextEmbedding(
            settings.sparse_model,
            cache_dir=cache,
            specific_model_path=pinned(
                SparseTextEmbedding, settings.sparse_model, cache
            ),
        )

    def embed_documents(self, texts: Sequence[str]) -> list[Encoded]:
        """Encode provision texts in batches, without the query prefix."""
        dense = self._dense.embed(texts, batch_size=self.batch_size)  # no prefix
        sparse = self._sparse.embed(texts, batch_size=self.batch_size)  # BM25 tf
        return _pair(dense, sparse)

    def embed_query(self, text: str) -> Encoded:
        """Encode a question, with the BGE query prefix on the dense side."""
        dense = self._dense.embed([QUERY_PREFIX + text])  # fastembed won't add it
        sparse = self._sparse.query_embed(text)  # token ids; IDF applied by Qdrant
        return _pair(dense, sparse)[0]


class CrossEncoderReranker:
    """Score each (question, passage) pair together. Slow, so only for a short list."""

    def __init__(self, model: str, cache_dir: Path | None = None) -> None:
        """Load the cross-encoder, downloading it to the cache the first time."""
        self.model = model
        cache = str(cache_dir) if cache_dir else None
        self._model = TextCrossEncoder(
            model,
            cache_dir=cache,
            specific_model_path=pinned(TextCrossEncoder, model, cache),
        )

    def rerank(self, query: str, documents: Sequence[str]) -> list[float]:
        """One score per passage, higher is more relevant; scores are logits."""
        return [float(s) for s in self._model.rerank(query, list(documents))]


def _pair(
    dense: Iterable[NDArray[Any]], sparse: Iterable[SparseEmbedding]
) -> list[Encoded]:
    """Zip dense and sparse embeddings into Encoded values, in order."""
    return [
        Encoded(
            dense=d.tolist(),
            sparse=models.SparseVector(
                indices=s.indices.tolist(), values=s.values.tolist()
            ),
        )
        for d, s in zip(dense, sparse, strict=True)
    ]
