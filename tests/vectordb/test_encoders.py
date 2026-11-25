"""Model pins: each default model loads from a fixed Hugging Face commit."""

from typing import Any

import pytest
from fastembed import SparseTextEmbedding, TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

from myapp.vectordb import encoders
from myapp.vectordb.encoders import REVISIONS, EmbeddingSettings, pinned
from myapp.vectordb.search import SearchSettings


def test_every_default_model_is_pinned() -> None:
    settings = EmbeddingSettings(_env_file=None)
    defaults = {settings.dense_model, settings.sparse_model}
    defaults.add(SearchSettings(_env_file=None).rerank_model)
    assert defaults <= REVISIONS.keys()
    assert all(len(sha) == 40 for sha in REVISIONS.values())


@pytest.mark.parametrize(
    ("kind", "model", "repo", "weights"),
    [
        (
            TextEmbedding,
            "BAAI/bge-small-en-v1.5",
            "Qdrant/bge-small-en-v1.5-onnx-Q",
            "model_optimized.onnx",
        ),
        (SparseTextEmbedding, "Qdrant/bm25", "Qdrant/bm25", "english.txt"),
        (
            TextCrossEncoder,
            "Xenova/ms-marco-MiniLM-L-6-v2",
            "Xenova/ms-marco-MiniLM-L-6-v2",
            "onnx/model.onnx",
        ),
    ],
)
def test_pinned_downloads_the_fixed_commit_and_only_the_model_files(
    monkeypatch: pytest.MonkeyPatch, kind: Any, model: str, repo: str, weights: str
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_download(repo_id: str, **kwargs: Any) -> str:
        calls.append({"repo_id": repo_id, **kwargs})
        return "/cache/snapshot"

    monkeypatch.setattr(encoders, "snapshot_download", fake_download)
    assert pinned(kind, model, "/cache") == "/cache/snapshot"
    assert calls[0]["repo_id"] == repo
    assert calls[0]["revision"] == REVISIONS[model]
    assert calls[0]["cache_dir"] == "/cache"
    assert weights in calls[0]["allow_patterns"]


def test_a_model_without_a_pin_loads_the_newest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_download(*args: object, **kwargs: object) -> str:
        raise AssertionError("an unpinned model is left to fastembed")

    monkeypatch.setattr(encoders, "snapshot_download", no_download)
    assert pinned(TextEmbedding, "BAAI/bge-base-en-v1.5", None) is None
