"""
Use case: build the ``tool_search`` vector index (Qdrant) from the tools
collection and their synthetic queries (``semantic_search`` collection).

Incremental. Every point records the hash of the text it was embedded from and of
its payload (see ``services/semantic_search/search_index.py``), so a run embeds
only new or changed text, rewrites only changed payloads, and deletes the points
of retired tools and replaced queries. ``recreate`` drops the collection first,
which is what switching the embedding model needs.

``build_name_index`` builds the experimental, BM25-only names collection
(``tool_search_exp_names``) the same way, without an embedder.

The dense model runs here, behind an ``Embedder``; BM25 is computed by Qdrant
itself from the text the index is handed, so a search client needs no tokenizer
of its own.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Protocol, Sequence, Tuple

from application.services.semantic_search.search_index import (
    INDEX_PROJECTION,
    SearchPoint,
    name_points,
    points_for,
)
from domain.repositories import Repositories

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    """Texts -> L2-normalised dense vectors, one per text."""

    dimension: int

    def __call__(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...


class ToolSearchIndex(Protocol):
    """The vector store (``QdrantToolSearchIndex`` satisfies it)."""

    def ensure_collection(
        self, dimension: Optional[int], recreate: bool = False
    ) -> None:
        """``dimension=None``: a sparse-only collection (no dense vector)."""
        ...

    def hashes(self) -> Dict[str, Tuple[Optional[str], Optional[str]]]:
        """Point id -> (text_hash, payload_hash) of every stored point."""
        ...

    def upsert(
        self,
        points: Sequence[SearchPoint],
        vectors: Optional[Sequence[Sequence[float]]],
    ) -> None: ...

    def set_payloads(self, points: Sequence[SearchPoint]) -> None: ...

    def delete(self, ids: Sequence[str]) -> None: ...


@dataclass
class Summary:
    embedded: int = 0
    payload_updated: int = 0
    unchanged: int = 0
    deleted: int = 0
    tools: int = 0

    def line(self) -> str:
        return " / ".join(f"{k}={v}" for k, v in self.__dict__.items())


def _queries_by_tool(repos: Repositories) -> Dict[str, dict]:
    return {
        doc["tool_id"]: doc
        for doc in repos.semantic_search.iter_generated()
        if doc.get("tool_id")
    }


def _batches(points: Iterable[SearchPoint], size: int) -> Iterable[List[SearchPoint]]:
    batch: List[SearchPoint] = []
    for point in points:
        batch.append(point)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _sync(
    points: Iterable[SearchPoint],
    index: ToolSearchIndex,
    stored: Dict[str, Tuple[Optional[str], Optional[str]]],
    embedder: Optional[Embedder],
    summary: Summary,
    *,
    limit: int,
    batch_size: int,
    dry_run: bool,
) -> None:
    """Upsert new/changed points, relabel changed payloads, delete the unseen."""
    seen: set[str] = set()
    for batch in _batches(points, batch_size):
        to_embed, to_relabel = [], []
        for point in batch:
            seen.add(point.id)
            text_hash, payload_hash = stored.get(point.id, (None, None))
            if text_hash != point.text_hash:
                to_embed.append(point)
            elif payload_hash != point.payload_hash:
                to_relabel.append(point)
            else:
                summary.unchanged += 1
        summary.embedded += len(to_embed)
        summary.payload_updated += len(to_relabel)
        if dry_run:
            continue
        if to_embed:
            vectors = embedder([p.dense_text for p in to_embed]) if embedder else None
            index.upsert(to_embed, vectors)
        if to_relabel:
            index.set_payloads(to_relabel)
        if summary.embedded and summary.embedded % (batch_size * 20) < len(to_embed):
            logger.info("Embedded %d points so far", summary.embedded)

    if not limit:
        stale = [pid for pid in stored if pid not in seen]
        summary.deleted = len(stale)
        if stale and not dry_run:
            index.delete(stale)


def _tools(repos: Repositories, limit: int, tool_ids: set[str]) -> Iterable[dict]:
    for tool in repos.tools.iter_projected(
        {}, INDEX_PROJECTION, limit=limit, batch_size=1000
    ):
        tool_ids.add(str(tool["_id"]))
        yield tool


def build_search_index(
    repos: Repositories,
    index: ToolSearchIndex,
    embedder: Embedder,
    *,
    recreate: bool = False,
    limit: int = 0,
    batch_size: int = 256,
    dry_run: bool = False,
) -> Summary:
    """
    Bring the index in line with the tools collection.

    ``limit`` indexes only the first N tools and deletes nothing (a partial run
    must not retire the rest). ``dry_run`` reports what would change, and touches
    nothing.
    """
    summary = Summary()
    if not dry_run:
        index.ensure_collection(embedder.dimension, recreate=recreate)
    stored = {} if recreate else index.hashes()
    queries = _queries_by_tool(repos)
    logger.info(
        "Indexing: %d points stored, %d tools with synthetic queries",
        len(stored),
        len(queries),
    )

    tool_ids: set[str] = set()
    _sync(
        points_for(_tools(repos, limit, tool_ids), queries),
        index,
        stored,
        embedder,
        summary,
        limit=limit,
        batch_size=batch_size,
        dry_run=dry_run,
    )
    summary.tools = len(tool_ids)
    return summary


def build_name_index(
    repos: Repositories,
    index: ToolSearchIndex,
    *,
    recreate: bool = False,
    limit: int = 0,
    batch_size: int = 256,
    dry_run: bool = False,
) -> Summary:
    """
    Bring the experimental names collection in line with the tools collection:
    one BM25-only ``name`` point per tool (see ``name_points``). No embedder;
    ``embedded`` counts points whose sparse text was (re)sent. Same ``limit`` and
    ``dry_run`` semantics as ``build_search_index``.
    """
    summary = Summary()
    if not dry_run:
        index.ensure_collection(None, recreate=recreate)
    stored = {} if recreate else index.hashes()
    logger.info("Indexing names: %d points stored", len(stored))

    tool_ids: set[str] = set()
    _sync(
        name_points(_tools(repos, limit, tool_ids)),
        index,
        stored,
        None,
        summary,
        limit=limit,
        batch_size=batch_size,
        dry_run=dry_run,
    )
    summary.tools = len(tool_ids)
    return summary
