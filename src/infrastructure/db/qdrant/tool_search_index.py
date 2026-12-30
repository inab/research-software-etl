"""
The ``tool_search`` Qdrant collection.

Named vectors:

- ``dense`` -- cosine, on every point (description and synthetic query).
- ``bm25`` -- sparse with the IDF modifier, on description points only. Qdrant
  computes it server-side (``qdrant/bm25``) from the text it is sent, and does the
  same for a query, so searchers need no tokenizer that matches ours.

Keyword payload indexes on what a search filters or groups on: ``tool_id``
(group-by), ``kind``, ``prompt_version`` and the ``FILTER_FIELDS`` (type, sources,
EDAM terms, license, tags). An existing collection gets any missing one on the
next run, without a rebuild.

The same class serves the experimental names collection (``tool_search_exp_names``):
sparse-only (``ensure_collection(None)``), with ``NAME_BM25_OPTIONS``. A searcher
must send a query ``Document`` with the same options, or the query is stemmed and
stop-worded while the documents were not.
"""

from __future__ import annotations

import logging
from typing import Dict, Optional, Sequence, Tuple

from qdrant_client import QdrantClient, models

from application.services.semantic_search.search_index import (
    FILTER_FIELDS,
    SearchPoint,
)

logger = logging.getLogger(__name__)

DENSE_VECTOR = "dense"
SPARSE_VECTOR = "bm25"
BM25_MODEL = "qdrant/bm25"
KEYWORD_FIELDS = ("tool_id", "kind", "prompt_version") + FILTER_FIELDS

# Names are identifiers, not prose: keep every token ("R", "a", "and" are names or
# parts of them) and do not stem ("genomics" must not match "genome"). Lowercasing
# stays on. ``avg_len`` (expected tokens per document; Qdrant's default of 256 is
# for prose) is a rough figure for name + labels.
NAME_BM25_OPTIONS = models.Bm25Config(
    stopwords=models.StopwordsSet(languages=[], custom=[]),
    stemmer=models.DisabledStemmerParams(type=models.NoStemmer.NONE),
    avg_len=3.0,
)


class QdrantToolSearchIndex:
    def __init__(
        self,
        url: str,
        collection_name: str = "tool_search",
        api_key: Optional[str] = None,
        timeout: int = 120,
        bm25_options: Optional[models.Bm25Config] = None,
    ) -> None:
        self.collection_name = collection_name
        self.bm25_options = bm25_options
        # cloud_inference: send `Document`s to the server for BM25 instead of
        # running fastembed locally.
        self.client = QdrantClient(
            url=url, api_key=api_key, timeout=timeout, cloud_inference=True
        )

    def ensure_collection(
        self, dimension: Optional[int], recreate: bool = False
    ) -> None:
        """``dimension=None`` makes a sparse-only collection."""
        exists = self.client.collection_exists(self.collection_name)
        if exists and recreate:
            logger.info("Dropping collection %s", self.collection_name)
            self.client.delete_collection(self.collection_name)
            exists = False
        if exists:
            params = self.client.get_collection(self.collection_name).config.params
            vectors = params.vectors or {}
            dense = vectors.get(DENSE_VECTOR) if isinstance(vectors, dict) else None
            if dimension is None:
                if dense is not None or SPARSE_VECTOR not in (
                    params.sparse_vectors or {}
                ):
                    raise ValueError(
                        f"Collection {self.collection_name} is not a sparse-only "
                        f"{SPARSE_VECTOR!r} collection; rebuild it with --recreate"
                    )
                self._ensure_payload_indexes()
                return
            if dense is None or dense.size != dimension:
                raise ValueError(
                    f"Collection {self.collection_name} has no {DENSE_VECTOR!r} vector "
                    f"of size {dimension}; rebuild it with --recreate"
                )
            self._ensure_payload_indexes()
            return

        logger.info(
            "Creating collection %s (dense=%s)", self.collection_name, dimension
        )
        self.client.create_collection(
            self.collection_name,
            vectors_config=(
                {}
                if dimension is None
                else {
                    DENSE_VECTOR: models.VectorParams(
                        size=dimension, distance=models.Distance.COSINE
                    )
                }
            ),
            sparse_vectors_config={
                SPARSE_VECTOR: models.SparseVectorParams(modifier=models.Modifier.IDF)
            },
        )
        self._ensure_payload_indexes()

    def _ensure_payload_indexes(self) -> None:
        """A keyword index on each of ``KEYWORD_FIELDS`` the collection lacks."""
        info = self.client.get_collection(self.collection_name)
        existing = set(info.payload_schema or {})
        for field_name in KEYWORD_FIELDS:
            if field_name in existing:
                continue
            logger.info(
                "Creating payload index %s.%s", self.collection_name, field_name
            )
            self.client.create_payload_index(
                self.collection_name,
                field_name=field_name,
                field_schema=models.PayloadSchemaType.KEYWORD,
                wait=True,
            )

    def hashes(self) -> Dict[str, Tuple[Optional[str], Optional[str]]]:
        found: Dict[str, Tuple[Optional[str], Optional[str]]] = {}
        offset = None
        while True:
            records, offset = self.client.scroll(
                self.collection_name,
                limit=10_000,
                offset=offset,
                with_payload=["text_hash", "payload_hash"],
                with_vectors=False,
            )
            for record in records:
                payload = record.payload or {}
                found[str(record.id)] = (
                    payload.get("text_hash"),
                    payload.get("payload_hash"),
                )
            if offset is None:
                return found

    def upsert(
        self,
        points: Sequence[SearchPoint],
        vectors: Optional[Sequence[Sequence[float]]],
    ) -> None:
        """``vectors=None`` for sparse-only points."""
        structs = []
        # Not `vectors or ...`: the embedder returns a numpy array, whose truth
        # value is ambiguous.
        dense: Sequence[Optional[Sequence[float]]] = (
            vectors if vectors is not None else [None] * len(points)
        )
        for point, vector in zip(points, dense):
            named: dict = {}
            if vector is not None:
                named[DENSE_VECTOR] = [float(x) for x in vector]
            if point.sparse_text:
                named[SPARSE_VECTOR] = models.Document(
                    text=point.sparse_text,
                    model=BM25_MODEL,
                    options=self.bm25_options,
                )
            structs.append(
                models.PointStruct(id=point.id, vector=named, payload=point.payload)
            )
        self.client.upsert(self.collection_name, points=structs, wait=True)

    def set_payloads(self, points: Sequence[SearchPoint]) -> None:
        self.client.batch_update_points(
            self.collection_name,
            update_operations=[
                models.OverwritePayloadOperation(
                    overwrite_payload=models.SetPayload(
                        payload=point.payload, points=[point.id]
                    )
                )
                for point in points
            ],
            wait=True,
        )

    def delete(self, ids: Sequence[str], chunk: int = 5000) -> None:
        for start in range(0, len(ids), chunk):
            self.client.delete(
                self.collection_name,
                points_selector=models.PointIdsList(
                    points=list(ids[start : start + chunk])
                ),
                wait=True,
            )
