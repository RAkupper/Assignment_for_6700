"""Hybrid search over the live provisions collection.

From the command line:
    python -m myapp.vectordb.search "Can I work off campus?" --visa F-1

Embedding is CPU work and the Qdrant client blocks, so call `Searcher.search`
from a plain `def` endpoint or through `asyncio.to_thread`, never bare inside
`async def`.
"""

import argparse
import math
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any, Protocol, cast, get_args

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from qdrant_client import QdrantClient, models

from myapp.ingest.schema import StudentVisa
from myapp.observability import setup_logging
from myapp.vectordb.collection import DENSE, SPARSE, QdrantSettings, get_client
from myapp.vectordb.encoders import (
    CrossEncoderReranker,
    EmbeddingSettings,
    Encoded,
    Encoder,
)


class SearchSettings(BaseSettings):
    """How many hits to return and the relevance cutoff, from SEARCH_* variables."""

    model_config = SettingsConfigDict(
        env_prefix="SEARCH_",
        env_file=".env",
        env_file_encoding="utf-8",
        str_strip_whitespace=True,
        extra="ignore",
    )
    k: int = Field(default=3, gt=0)
    candidate_k: int = Field(default=50, gt=0)  # per branch, before fusion
    min_relevance: float = Field(default=0.65, ge=-1.0, le=1.0)  # without a reranker
    # A cross-encoder rereads the fused candidates with the question and decides
    # relevance instead of the dense cosine alone. "" turns it off (#57).
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    rerank_candidates: int = Field(default=20, gt=0, le=100)
    min_rerank: float = Field(default=-1.0, ge=-20.0, le=20.0)  # tuned on the test set
    # "All visa types" means every student visa plus the general sections, not the
    # H, L, O, Q and other classes that make up most of 8 CFR 214 (#57, cause 2).
    all_means_students: bool = True
    # How much of a hit's subparagraphs to return when its text ends in a colon.
    expand_chars: int = Field(default=3000, ge=0, le=20000)


STUDENT_VISAS = list(get_args(StudentVisa))
EXPAND_DEPTH = 2  # subparagraphs, and theirs


class QueryEncoder(Protocol):
    """What the searcher needs from an encoder; tests pass a fake."""

    def embed_query(self, text: str) -> Encoded:
        """Encode a question for search."""


class Reranker(Protocol):
    """What the searcher needs from a reranker; tests pass a fake."""

    def rerank(self, query: str, documents: Sequence[str]) -> list[float]:
        """One score per document, higher is more relevant."""


class Hit(BaseModel):
    """One retrieved provision. `model_dump()` gives the baseline's dict shape.

    `status` is the version's status today. For an `as_of` search, a superseded
    hit was the rule on that date: present it as the rule then, not as outdated.
    """

    model_config = ConfigDict(frozen=True)

    provision_id: str  # the exact citation
    score: float  # reranker score, or RRF without one: compare within one list only
    relevance: float  # dense cosine to the question: comparable across questions
    heading_path: str
    parent_text: str  # the parent's lead-in, e.g. "...is admitted if:"
    text: str
    source: str
    authority: str
    status: str
    visa_types: list[str]
    valid_from: str | None
    valid_to: str | None
    url: str | None = None  # official text, as it read on the search's as_of date
    parent_id: str | None = None
    # When the text ends in a colon, the subparagraphs it leads into, in order.
    children: list["SubParagraph"] = []
    # The window of a long provision that matched; the reranker and the prompt
    # excerpt use it. Not part of the API response.
    matched_text: str = Field(default="", exclude=True)
    expand: bool = Field(default=False, exclude=True)


class SubParagraph(BaseModel):
    """One subparagraph returned with a hit whose text leads into it."""

    model_config = ConfigDict(frozen=True)

    provision_id: str
    label: str  # its marker and heading, e.g. "(A) General"
    text: str


def build_filter(
    as_of: date | None = None,
    visa_type: str | None = None,
    sources: list[str] | None = None,
    include_proposed: bool = False,
    students_only: bool = False,
) -> models.Filter:
    """In force on `as_of` (today by default), plus the optional narrowing filters.

    With no visa type, `students_only` keeps student visas and untagged sections.
    """
    day = as_of or datetime.now(UTC).date()
    when = datetime(day.year, day.month, day.day, tzinfo=UTC)
    from_null = models.IsNullCondition(is_null=models.PayloadField(key="valid_from"))
    to_null = models.IsNullCondition(is_null=models.PayloadField(key="valid_to"))
    started = models.FieldCondition(
        key="valid_from", range=models.DatetimeRange(lte=when)
    )
    not_ended = models.FieldCondition(
        key="valid_to", range=models.DatetimeRange(gt=when)
    )
    must: list[Any] = [
        models.Filter(should=[from_null, started]),
        models.Filter(should=[to_null, not_ended]),
    ]
    wanted = [visa_type] if visa_type else STUDENT_VISAS if students_only else None
    if wanted:
        tagged = models.FieldCondition(
            key="visa_types", match=models.MatchAny(any=wanted)
        )
        untagged = models.IsEmptyCondition(
            is_empty=models.PayloadField(key="visa_types")
        )  # empty means the provision applies to every visa type
        must.append(models.Filter(should=[tagged, untagged]))
    if sources:
        must.append(
            models.FieldCondition(key="source", match=models.MatchAny(any=sources))
        )
    excluded = ["withdrawn"] if include_proposed else ["withdrawn", "proposed"]
    dropped = models.FieldCondition(key="status", match=models.MatchAny(any=excluded))
    return models.Filter(must=must, must_not=dropped)


class Searcher:
    """Holds the client and loaded models; create once per process."""

    def __init__(
        self,
        client: QdrantClient,
        encoder: QueryEncoder,
        collection: str,
        settings: SearchSettings | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        """Search `collection`, normally the alias; rerank when given a reranker."""
        self.client = client
        self.encoder = encoder
        self.collection = collection  # the alias, so a rollback needs no restart
        self.settings = settings or SearchSettings()
        self.reranker = reranker

    @classmethod
    def from_settings(cls) -> "Searcher":
        """Connect and load the models from environment settings."""
        settings = QdrantSettings()
        embedding = EmbeddingSettings()
        search = SearchSettings()
        reranker = (
            CrossEncoderReranker(search.rerank_model, embedding.cache_dir)
            if search.rerank_model
            else None
        )
        return cls(
            get_client(settings), Encoder(embedding), settings.alias, search, reranker
        )

    def search(
        self,
        query: str,
        k: int | None = None,
        as_of: date | None = None,
        visa_type: str | None = None,
        sources: list[str] | None = None,
        include_proposed: bool = False,
        min_relevance: float | None = None,
    ) -> list[Hit]:
        """Top `k` provisions for `query`: dense and BM25 fused with RRF, then reranked.

        With a reranker, hits scoring below `min_rerank` are dropped; without one,
        hits below `min_relevance`. Passing `min_relevance` applies it either way.
        An empty list means nothing in the rules is close enough to answer from.
        """
        if not query.strip():
            return []
        k = k or self.settings.k
        if min_relevance is not None:
            cutoff = min_relevance
        elif self.reranker is not None:
            cutoff = -1.0  # every cosine passes; the reranker decides
        else:
            cutoff = self.settings.min_relevance
        fused = max(k, self.settings.rerank_candidates) if self.reranker else k
        limit = self.settings.candidate_k
        q = self.encoder.embed_query(query)
        where = build_filter(
            as_of,
            visa_type,
            sources,
            include_proposed,
            students_only=self.settings.all_means_students,
        )
        result = self.client.query_points(
            self.collection,
            prefetch=[
                models.Prefetch(query=q.dense, using=DENSE, filter=where, limit=limit),
                models.Prefetch(
                    query=q.sparse, using=SPARSE, filter=where, limit=limit
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=where,
            limit=fused,
            with_payload=True,
            with_vectors=[DENSE],
        )
        hits = [_hit(p, _cosine(q.dense, _dense_of(p)), as_of) for p in result.points]
        hits = [h for h in hits if h.relevance >= cutoff]
        if self.reranker is not None and hits:
            scores = self.reranker.rerank(query, [_passage(h) for h in hits])
            ranked = sorted(zip(scores, hits, strict=True), key=lambda p: -p[0])
            floor = self.settings.min_rerank
            hits = [
                h.model_copy(update={"score": round(s, 4)})
                for s, h in ranked
                if s >= floor
            ]
        return [self._with_children(h, as_of) for h in _unique(hits)[:k]]

    def _with_children(self, hit: Hit, as_of: date | None) -> Hit:
        """Add the subparagraphs a hit leads into, within `expand_chars`."""
        if not hit.expand or not self.settings.expand_chars:
            return hit
        found: list[SubParagraph] = []
        self._collect(hit.provision_id, as_of, found, depth=1)
        return hit.model_copy(update={"children": found})

    def _collect(
        self, parent: str, as_of: date | None, found: list[SubParagraph], depth: int
    ) -> None:
        """Append the subparagraphs under `parent` in force on `as_of`, in order."""
        where = build_filter(as_of)  # the date only; children share the parent's tags
        assert where.must is not None and isinstance(where.must, list)
        where.must += [
            models.FieldCondition(
                key="parent_id", match=models.MatchValue(value=parent)
            ),
            models.FieldCondition(key="chunk", match=models.MatchValue(value=0)),
        ]
        records, _ = self.client.scroll(
            self.collection,
            scroll_filter=where,
            limit=100,
            with_payload=["provision_id", "heading_path", "text", "ordinal", "expand"],
            with_vectors=False,
        )
        rows = sorted((r.payload or {} for r in records), key=lambda p: p["ordinal"])
        for row in rows:
            used = sum(len(c.text) for c in found)
            if used >= self.settings.expand_chars:
                return
            label = row.get("heading_path", "").rsplit(" > ", 1)[-1]
            text = row["text"][: self.settings.expand_chars - used]
            found.append(
                SubParagraph(provision_id=row["provision_id"], label=label, text=text)
            )
            if row.get("expand") and depth < EXPAND_DEPTH:
                self._collect(row["provision_id"], as_of, found, depth + 1)


def _unique(hits: list[Hit]) -> list[Hit]:
    """The best window of each provision version; a long one has several."""
    seen: set[tuple[str, str | None]] = set()
    kept = []
    for h in hits:
        key = (h.provision_id, h.valid_from)
        if key not in seen:
            seen.add(key)
            kept.append(h)
    return kept


def _passage(hit: Hit) -> str:
    """The lead-in and the matched window, as they were embedded."""
    return f"{hit.parent_text} {hit.matched_text or hit.text}".strip()


def _dense_of(point: models.ScoredPoint) -> list[float]:
    """A point's dense vector, which the search asked Qdrant to return."""
    vectors = point.vector
    assert isinstance(vectors, dict)  # named vectors, requested above
    return cast(list[float], vectors[DENSE])  # dense is a flat list of floats


def _cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity of two vectors; 0 when either is all zeros."""
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / norm if norm else 0.0


# "8 CFR 214.2(f)(9)(i)" and definitions like '8 CFR 214.1(a)(2) "term"'
CFR_CITATION = re.compile(r"^(\d+) CFR (\d+[a-z]?\.\d+[a-z]?)((?:\([^()\s]+\))*)")


def source_url(provision_id: str, source: str, as_of: date | None = None) -> str | None:
    """ECFR link to the paragraph; a dated link when the question is historical."""
    match = CFR_CITATION.match(provision_id) if source == "ecfr" else None
    if match is None:
        return None
    title, section, paragraphs = match.groups()
    when = f"on/{as_of.isoformat()}" if as_of else "current"
    anchor = f"#p-{section}{paragraphs}" if paragraphs else ""
    return f"https://www.ecfr.gov/{when}/title-{title}/section-{section}{anchor}"


def _hit(point: models.ScoredPoint, relevance: float, as_of: date | None = None) -> Hit:
    """A Hit from a Qdrant point, with its relevance and eCFR link."""
    p = point.payload or {}
    return Hit(
        provision_id=p["provision_id"],
        score=point.score,
        relevance=round(relevance, 4),
        heading_path=p.get("heading_path", ""),
        parent_text=p.get("parent_text", ""),
        text=p["text"],
        source=p["source"],
        authority=p["authority"],
        status=p["status"],
        visa_types=p.get("visa_types", []),
        valid_from=p.get("valid_from"),
        valid_to=p.get("valid_to"),
        url=source_url(p["provision_id"], p["source"], as_of),
        parent_id=p.get("parent_id"),
        matched_text=p.get("chunk_text", ""),
        expand=bool(p.get("expand")),
    )


def main(argv: Sequence[str] | None = None) -> None:
    """Search from the command line and print each hit with its scores."""
    parser = argparse.ArgumentParser(description="Search the live collection.")
    parser.add_argument("query")
    parser.add_argument("-k", type=int)
    parser.add_argument("--visa")
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--source", action="append")
    parser.add_argument("--include-proposed", action="store_true")
    parser.add_argument("--min-relevance", type=float)
    args = parser.parse_args(argv)
    setup_logging(json_lines=False)
    hits = Searcher.from_settings().search(
        args.query,
        k=args.k,
        as_of=args.as_of,
        visa_type=args.visa,
        sources=args.source,
        include_proposed=args.include_proposed,
        min_relevance=args.min_relevance,
    )
    for h in hits:
        logger.info(
            f"rel {h.relevance:.3f}  score {h.score:.3f}  {h.provision_id}  "
            f"[{h.authority}, {h.status}]"
        )
        logger.info(f"       {h.text[:150]}")
    if not hits:
        logger.info("nothing relevant enough: ask your DSO")


if __name__ == "__main__":
    main()
