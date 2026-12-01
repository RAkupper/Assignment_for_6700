"""Build a new Qdrant collection version from catalog.sqlite.

Run as a one-off task, never at app startup:
    docker compose run --rm jobs python -m myapp.vectordb.loader --activate
"""

import argparse
import json
import sqlite3
import uuid
from collections import defaultdict
from collections.abc import Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import islice
from pathlib import Path
from typing import Any, Protocol

from loguru import logger
from qdrant_client import QdrantClient, models

from myapp.config import IngestSettings
from myapp.ingest.catalog import catalog_path
from myapp.observability import setup_logging
from myapp.vectordb.collection import (
    DENSE,
    SPARSE,
    QdrantSettings,
    create_collection,
    current_target,
    get_client,
    next_version,
    point_alias,
    versioned_name,
)
from myapp.vectordb.encoders import EmbeddingSettings, Encoded, Encoder

POINT_NAMESPACE = uuid.UUID("5b6f2c1e-6f1a-4b8e-9a8e-2f6d1c3b7a90")  # never change

LEAD_WORDS = 60  # parent lead-in kept short so chunks stay under 512 tokens
# Retrieval units (#57, cause 1). BGE reads 512 tokens, so a provision over
# LONG_WORDS is embedded as overlapping windows, each its own point; a provision
# that ends in a colon is embedded with the start of the subparagraphs it leads
# into, and search returns those subparagraphs with it.
LONG_WORDS = 200
WINDOW_WORDS = 150
WINDOW_OVERLAP = 40
CHILD_WORDS = 120
LEADS_IN = (":", "\u2014", "\u2013", "-")  # "...if:" or "...the following\u2014"
SCHEMA_REQUIRED = 3  # versioned headings and parents arrived in migration 0003

VERSIONS_SQL = """
SELECT p.provision_id, p.source, p.authority,
       coalesce(v.heading_path, p.heading_path) AS heading_path,
       coalesce(v.visa_types, p.visa_types) AS visa_types,
       CASE WHEN v.heading_path IS NULL THEN p.parent_id ELSE v.parent_id END
           AS parent_id,
       coalesce(v.ordinal, p.ordinal) AS ordinal,
       v.version, v.text, v.status, v.valid_from, v.valid_to
FROM provision_versions v
JOIN provisions p ON p.provision_id = v.provision_id
JOIN fetches f ON f.fetch_id = v.fetch_id
JOIN runs r ON r.run_id = f.parsed_by_run
WHERE r.status = 'succeeded'
ORDER BY p.provision_id, v.version
"""

FRESHNESS_SQL = """
SELECT (SELECT max(f.source_version) FROM fetches f
          JOIN runs r ON r.run_id = f.parsed_by_run WHERE r.status = 'succeeded'),
       (SELECT max(finished_at) FROM runs
          WHERE command = 'fetch' AND status = 'succeeded')
"""


class CatalogTooOldError(RuntimeError):
    """The catalog predates the schema this loader reads."""


class DocumentEncoder(Protocol):
    """What the loader needs from an encoder; tests pass a fake."""

    dense_model: str
    dim: int

    def embed_documents(self, texts: Sequence[str]) -> list[Encoded]:
        """Encode provision texts for storage."""


@dataclass(frozen=True)
class Chunk:
    """One piece of a provision version to embed, with the payload stored beside it."""

    provision_id: str
    version: int
    chunk: int
    text: str  # what gets embedded: heading path and lead-in prepended
    payload: dict[str, Any]


def point_id(provision_id: str, version: int, chunk: int) -> str:
    """UUIDv5 per the handoff contract, so reloading updates in place."""
    return str(uuid.uuid5(POINT_NAMESPACE, f"{provision_id}|{version}|{chunk}"))


def to_rfc3339(value: str | None) -> str | None:
    """Dates and naive timestamps become UTC, as Qdrant's datetime index wants."""
    if value is None:
        return None
    dt = datetime.fromisoformat(value)
    dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return dt.isoformat().replace("+00:00", "Z")


def _lead(text: str | None) -> str:
    """The first LEAD_WORDS words of a parent's text, with "..." if cut."""
    words = (text or "").split()
    return " ".join(words[:LEAD_WORDS]) + (" ..." if len(words) > LEAD_WORDS else "")


def windows(text: str) -> list[str]:
    """The whole text, or overlapping windows of it when it is too long to embed."""
    words = text.split()
    if len(words) <= LONG_WORDS:
        return [text]
    step = WINDOW_WORDS - WINDOW_OVERLAP
    starts = range(0, len(words) - WINDOW_OVERLAP, step)
    return [" ".join(words[i : i + WINDOW_WORDS]) for i in starts]


def _in_force(row: sqlite3.Row, day: str | None) -> bool:
    """Whether a version was in force on `day`; None is before the window began."""
    when = day or ""
    return (row["valid_from"] or "") <= when and (
        row["valid_to"] is None or row["valid_to"] > when
    )


def _date(value: str | None) -> str | None:
    """The date part of a stored date or timestamp, or None."""
    return value[:10] if value else None


def read_chunks(catalog: Path) -> Iterator[Chunk]:
    """Chunks for every provision version, embedded with its parent's lead-in."""
    uri = f"file:{catalog}?mode=ro"  # the loader never writes the catalog
    with closing(sqlite3.connect(uri, uri=True)) as con:
        con.row_factory = sqlite3.Row
        have = con.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
        if (have or 0) < SCHEMA_REQUIRED:
            raise CatalogTooOldError(
                f"catalog schema is at {have}, the loader needs {SCHEMA_REQUIRED}: "
                "run python -m myapp.ingest.catalog migrate"
            )
        rows = con.execute(VERSIONS_SQL).fetchall()
        as_of, checked = con.execute(FRESHNESS_SQL).fetchone()
    by_id: dict[str, list[sqlite3.Row]] = defaultdict(list)
    kids: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        by_id[row["provision_id"]].append(row)
        if row["parent_id"]:
            kids[row["parent_id"]].append(row)
    freshness = {"data_as_of": _date(as_of), "checked_on": _date(checked)}
    for row in rows:
        day = row["valid_from"]
        parent = next(
            (p for p in reversed(by_id.get(row["parent_id"], [])) if _in_force(p, day)),
            None,
        )
        children = sorted(
            (c for c in kids.get(row["provision_id"], []) if _in_force(c, day)),
            key=lambda c: c["ordinal"],
        )
        yield from _chunks(row, parent, children, freshness)


def _chunks(
    row: sqlite3.Row,
    parent: sqlite3.Row | None,
    children: list[sqlite3.Row],
    freshness: dict[str, str | None],
) -> Iterator[Chunk]:
    """The points for one provision version: one per window of its text."""
    heading = row["heading_path"] or ""
    lead = _lead(parent["text"] if parent else None)
    text = row["text"]
    expand = bool(children) and text.rstrip().endswith(LEADS_IN)
    pieces = windows(text)
    follow = ""
    if expand and len(pieces) == 1:
        words = " ".join(c["text"] for c in children).split()
        follow = " ".join(words[:CHILD_WORDS])
    for number, piece in enumerate(pieces):
        payload = {
            "provision_id": row["provision_id"],
            "version": row["version"],
            "chunk": number,
            "source": row["source"],
            "authority": row["authority"],
            "status": row["status"],
            "visa_types": json.loads(row["visa_types"] or "[]"),
            "valid_from": to_rfc3339(row["valid_from"]),
            "valid_to": to_rfc3339(row["valid_to"]),  # None means in force now
            "heading_path": heading,
            "parent_id": row["parent_id"],
            "ordinal": row["ordinal"],
            "parent_text": lead,
            "text": text,  # the whole provision, on every window
            "chunk_text": piece,  # the part this point was embedded from
            "expand": expand,  # its subparagraphs carry the content
            **freshness,
        }
        embedded = " ".join(
            x for x in (f"{heading}." if heading else "", lead, piece, follow) if x
        )
        yield Chunk(row["provision_id"], row["version"], number, embedded, payload)


def _batches(chunks: Iterator[Chunk], size: int) -> Iterator[list[Chunk]]:
    """Group chunks into lists of at most `size`."""
    while batch := list(islice(chunks, size)):
        yield batch


def load(
    client: QdrantClient,
    encoder: DocumentEncoder,
    catalog: Path,
    collection: str,
    batch_size: int = 128,
) -> int:
    """Embed and upsert every chunk into `collection`. Returns the point count."""
    total = 0
    for batch in _batches(read_chunks(catalog), batch_size):
        encoded = encoder.embed_documents([c.text for c in batch])
        points = [
            models.PointStruct(
                id=point_id(c.provision_id, c.version, c.chunk),
                vector={DENSE: e.dense, SPARSE: e.sparse},
                payload=c.payload | {"embed_model": encoder.dense_model},
            )
            for c, e in zip(batch, encoded, strict=True)
        ]
        client.upsert(collection, points=points, wait=True)
        total += len(points)
        logger.info("upserted {} points ({} total)", len(points), total)  # counts only
    return total


def build(
    client: QdrantClient,
    encoder: DocumentEncoder,
    catalog: Path,
    alias: str,
    version: int | None = None,
    replace: bool = False,
    activate: bool = False,
) -> str:
    """Load into `<alias>_v<version>` (next free version by default). Returns its name.

    Never touches the live collection: a rebuild is always a new or non-live version.
    """
    name = versioned_name(alias, version or next_version(client, alias))
    if client.collection_exists(name):
        if name == current_target(client, alias):
            raise ValueError(f"{name} is live; build a new version instead")
        if client.count(name).count and not replace:
            raise ValueError(f"{name} already has points; pass replace to rebuild it")
        client.delete_collection(name)  # empty or partial, and not live
    create_collection(client, name, encoder.dim)
    total = load(client, encoder, catalog, name)
    logger.info("loaded {} points into {}", total, name)
    if activate:
        previous = point_alias(client, alias, name)
        logger.info("alias {}: {} -> {}", alias, previous, name)
    return name


def main(argv: Sequence[str] | None = None) -> None:
    """Build a collection version from the catalog, and move the alias if asked."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path)  # default: INGEST_DATA_DIR's catalog
    parser.add_argument("--version", type=int)  # default: next free version
    parser.add_argument("--replace", action="store_true")  # rebuild a non-live one
    parser.add_argument("--activate", action="store_true")  # move the alias after
    args = parser.parse_args(argv)
    setup_logging(json_lines=False)

    settings = QdrantSettings()
    try:
        build(
            get_client(settings),
            Encoder(EmbeddingSettings()),
            args.catalog or catalog_path(IngestSettings()),
            settings.alias,
            version=args.version,
            replace=args.replace,
            activate=args.activate,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
