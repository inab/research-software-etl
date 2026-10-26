from __future__ import annotations

import logging
from typing import Any

import requests

logger = logging.getLogger("rs-etl-pipeline")


class ObservatoryApiClient:
    """
    Client for the observatory API's admin operations.

    The only call the pipeline makes here is the reindex: merge builds a fresh
    tools collection that has nothing but its default ``_id`` index, so the
    API's `/search` text index and filter indexes have to be built before that
    collection is queried -- on the staging collection, before promotion, since
    renaming a collection keeps its indexes. The index *definitions* live in
    the API repo (they encode its query shapes and a collation that must match
    the search route); this client only triggers them.
    """

    REINDEX_PATH = "/admin/reindex"

    def __init__(self, base_url: str, token: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def ensure_tools_indexes(
        self,
        force_text: bool = False,
        collection: str | None = None,
        timeout: float = 300.0,
    ) -> dict[str, Any]:
        """
        Ask the API to (re)create the tools/stats indexes. Idempotent server-side.

        ``force_text`` drops and rebuilds the text index (needed only when its
        fields/weights change). ``collection`` names the tools collection to
        index -- the staging one, so its indexes exist before it is promoted;
        omitted, the API indexes its configured live collection. The API accepts
        only ``<tools>`` and ``<tools>_next`` (400) and an existing collection
        (404). Raises on a non-2xx response; the response's
        ``tools.collection`` says which collection was actually indexed.
        """
        url = f"{self.base_url}{self.REINDEX_PATH}"
        headers = {"Authorization": f"Bearer {self.token}"}
        body: dict[str, Any] = {"force_text": force_text}
        if collection is not None:
            body["collection"] = collection
        logger.info(
            "Requesting tools reindex: POST %s (force_text=%s, collection=%s)",
            url,
            force_text,
            collection or "<live>",
        )

        response = requests.post(url, headers=headers, json=body, timeout=timeout)
        response.raise_for_status()
        return response.json()
