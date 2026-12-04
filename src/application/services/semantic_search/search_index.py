"""
The points of the ``tool_search`` Qdrant collection, built from a tool and its
synthetic queries.

Two kinds of point per tool, told apart by ``payload.kind``:

- ``description`` -- one per tool. A dense vector over the record (name,
  description, EDAM topics, operations, input/output formats) and a BM25 sparse
  vector over a wider text (every description and every name the tool goes by),
  so an exact tool name or a rare term still ranks.
- ``synthetic_query`` -- one per stored query (``semantic_search`` collection),
  dense only.

A third kind lives in its own, experimental collection (``tool_search_exp_names``):

- ``name`` -- one per tool, BM25 only, over the tool's name and labels
  (``name_points``). It has no dense vector, so ``dense_text`` is empty.

A search groups hits by ``tool_id``. Every point carries what a search filters on
(``FILTER_FIELDS``): the tool's ``type``, the registries it was merged from
(``sources``), its EDAM ``topics``, ``operations``, ``input`` and ``output`` terms,
its ``license`` names and its ``tags``, and, for queries, the ``prompt_version``
that wrote them. The observatory API filters on these in Qdrant, so a filtered
search ranks among the matching tools only. EDAM terms are stored as ``term_key``
(trimmed, leading quote dropped, lowercased); the API normalises its filter values
the same way, so Qdrant is never stricter than the API's MongoDB filters.

Point ids are derived from the tool id and the text's role, so re-indexing
overwrites rather than duplicates. ``text_hash`` lets a run skip re-embedding a
point whose text has not changed, ``payload_hash`` skip rewriting one whose
payload has not either. Everything here is pure.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

from application.services.semantic_search.synthetic_queries import (
    STATUS_GENERATED,
    _descriptions,
    _terms,
)

KIND_DESCRIPTION = "description"
KIND_SYNTHETIC_QUERY = "synthetic_query"
KIND_NAME = "name"

# Stable namespace for point ids: uuid5(namespace, "<tool_id>:<role>").
_POINT_NAMESPACE = uuid.UUID("6f1d1c6e-3b0a-5d43-9b7e-6a2c4e0f1a77")

MAX_DENSE_DESCRIPTION_CHARS = 2000

# The tool fields the index reads.
INDEX_PROJECTION = {
    "_id": 1,
    "data.name": 1,
    "data.label": 1,
    "data.preferred_label": 1,
    "data.other_names": 1,
    "data.type": 1,
    "data.source": 1,
    "data.description": 1,
    "data.documentation": 1,
    "data.topics": 1,
    "data.operations": 1,
    "data.input": 1,
    "data.output": 1,
    "data.license": 1,
    "data.tags": 1,
}

# Payload fields a search filters on (each gets a keyword index).
FILTER_FIELDS = (
    "type", "sources", "topics", "operations", "input", "output", "license", "tags",
)


@dataclass
class SearchPoint:
    id: str
    payload: Dict[str, Any]
    # Embedded into the dense vector; empty for sparse-only points.
    dense_text: str
    # Tokenised into the BM25 sparse vector; None for points without one.
    sparse_text: Optional[str] = None
    # What the vectors were computed from: a change means re-embedding.
    text_hash: str = field(init=False)
    # Everything else: a change means rewriting the payload only.
    payload_hash: str = field(init=False)

    def __post_init__(self) -> None:
        self.text_hash = text_hash(self.dense_text, self.sparse_text)
        self.payload_hash = hashlib.sha256(
            json.dumps(self.payload, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        self.payload["text_hash"] = self.text_hash
        self.payload["payload_hash"] = self.payload_hash


def point_id(tool_id: str, role: str) -> str:
    return str(uuid.uuid5(_POINT_NAMESPACE, f"{tool_id}:{role}"))


def text_hash(dense_text: str, sparse_text: Optional[str]) -> str:
    h = hashlib.sha256(dense_text.encode("utf-8"))
    h.update(b"\x00")
    h.update((sparse_text or "").encode("utf-8"))
    return h.hexdigest()


def _strings(values: Any) -> List[str]:
    if isinstance(values, str):
        values = [values]
    return sorted({v.strip() for v in values or [] if isinstance(v, str) and v.strip()})


def term_key(term: str) -> str:
    """
    An EDAM term as a filter matches it: trimmed, leading quote dropped (an import
    artefact, '"Allergy'), lowercased. MUST match the observatory API's
    ``term_key`` (app/services/semantic_search/index.py).
    """
    return term.strip().lstrip('"').strip().lower()


def _term_keys(items: Any) -> List[str]:
    return sorted({k for k in map(term_key, _terms(items)) if k})


def _license_names(items: Any) -> List[str]:
    return _strings(
        [item.get("name") for item in items or [] if isinstance(item, dict)]
    )


def _display_name(data: dict) -> str:
    return (data.get("preferred_label") or data.get("name") or "").strip()


def _names(data: dict) -> List[str]:
    """Every name the tool goes by, deduplicated case-insensitively."""
    seen: set[str] = set()
    names = []
    for name in (
        [_display_name(data), data.get("name")]
        + _strings(data.get("label"))
        + _strings(data.get("other_names"))
    ):
        if isinstance(name, str) and name.strip() and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name.strip())
    return names


def _annotations(data: dict) -> List[str]:
    lines = []
    for label, terms in (
        ("Topics", _terms(data.get("topics"))),
        ("Operations", _terms(data.get("operations"))),
        ("Input", _terms(data.get("input"))),
        ("Output", _terms(data.get("output"))),
    ):
        if terms:
            lines.append(f"{label}: {', '.join(terms)}.")
    return lines


def description_dense_text(data: dict) -> str:
    """Name, the longest description, then the EDAM annotations."""
    parts = []
    name = _display_name(data)
    descriptions = _descriptions(data)
    if descriptions:
        description = descriptions[0][:MAX_DENSE_DESCRIPTION_CHARS].strip()
        parts.append(f"{name}: {description}" if name else description)
    elif name:
        parts.append(name)
    parts.extend(_annotations(data))
    return "\n".join(parts)


def description_sparse_text(data: dict) -> str:
    """Every name and every distinct description, then the EDAM annotations."""
    return "\n".join(_names(data) + _descriptions(data) + _annotations(data))


def name_sparse_text(data: dict) -> str:
    """The tool's name and labels, deduplicated case-insensitively."""
    seen: set[str] = set()
    names = []
    for name in [data.get("name")] + _strings(data.get("label")):
        if isinstance(name, str) and name.strip() and name.strip().lower() not in seen:
            seen.add(name.strip().lower())
            names.append(name.strip())
    return "\n".join(names)


def _base_payload(tool: dict) -> Dict[str, Any]:
    data = tool.get("data") or {}
    return {
        "tool_id": str(tool["_id"]),
        "name": _display_name(data),
        "type": _strings(data.get("type")),
        "sources": _strings(data.get("source")),
        "topics": _term_keys(data.get("topics")),
        "operations": _term_keys(data.get("operations")),
        "input": _term_keys(data.get("input")),
        "output": _term_keys(data.get("output")),
        "license": _license_names(data.get("license")),
        "tags": _strings(data.get("tags")),
    }


def tool_points(tool: dict, queries_doc: Optional[dict] = None) -> List[SearchPoint]:
    """The description point of ``tool`` and one point per stored synthetic query."""
    data = tool.get("data") or {}
    tool_id = str(tool["_id"])
    points = []

    dense = description_dense_text(data)
    if dense:
        points.append(
            SearchPoint(
                id=point_id(tool_id, KIND_DESCRIPTION),
                payload={
                    **_base_payload(tool),
                    "kind": KIND_DESCRIPTION,
                    "text": dense,
                },
                dense_text=dense,
                sparse_text=description_sparse_text(data),
            )
        )

    if queries_doc and queries_doc.get("status") == STATUS_GENERATED:
        # Ids are keyed on the query text, not its position: a regeneration that
        # keeps some queries keeps their points (and their embeddings).
        for query in dict.fromkeys(q.strip() for q in queries_doc.get("queries") or []):
            if not query:
                continue
            points.append(
                SearchPoint(
                    id=point_id(tool_id, f"{KIND_SYNTHETIC_QUERY}:{query}"),
                    payload={
                        **_base_payload(tool),
                        "kind": KIND_SYNTHETIC_QUERY,
                        "text": query,
                        "prompt_version": queries_doc.get("prompt_version"),
                        "model": queries_doc.get("model"),
                    },
                    dense_text=query,
                )
            )
    return points


def points_for(
    tools: Iterable[dict], queries_by_tool: Dict[str, dict]
) -> Iterable[SearchPoint]:
    for tool in tools:
        yield from tool_points(tool, queries_by_tool.get(str(tool["_id"])))


def name_points(tools: Iterable[dict]) -> Iterable[SearchPoint]:
    """One sparse-only ``name`` point per tool that has a name or a label."""
    for tool in tools:
        text = name_sparse_text(tool.get("data") or {})
        if not text:
            continue
        yield SearchPoint(
            id=point_id(str(tool["_id"]), KIND_NAME),
            payload={**_base_payload(tool), "kind": KIND_NAME, "text": text},
            dense_text="",
            sparse_text=text,
        )
