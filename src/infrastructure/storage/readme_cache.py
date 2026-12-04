"""
GitHub READMEs for synthetic queries (prompt version 2), cached in a JSONL file.

One row per repository: ``{"owner", "repo", "readme", "fetched_at"}``, with
``readme`` null when the github-metadata-api found none (or the fetch failed --
``GitHubClient.get_readme_via_metadata`` does not tell the two apart). A fetch
takes ~7 s, and the cache is also what keeps a tool's ``input_hash`` stable:
a cached README is never refetched, so upstream README edits do not regenerate
queries. Pass ``refetch_missing`` to retry the null rows.

Rows are appended as they are fetched, so an interrupted run keeps its progress;
when a repository appears twice, the last row wins.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, Optional, Tuple

logger = logging.getLogger(__name__)

Repo = Tuple[str, str]


class ReadmeCache:
    def __init__(
        self,
        path: Path,
        fetch: Optional[Callable[[str, str], Optional[str]]] = None,
        workers: int = 4,
        refetch_missing: bool = False,
    ) -> None:
        """``fetch`` (owner, repo) -> README; None makes the cache read-only."""
        self.path = Path(path)
        self.fetch = fetch
        self.workers = workers
        self.refetch_missing = refetch_missing

    def load(self) -> Dict[Repo, Optional[str]]:
        cached: Dict[Repo, Optional[str]] = {}
        if not self.path.exists():
            return cached
        with self.path.open(encoding="utf-8") as handle:
            for number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    logger.warning(f"Skipping line {number} of {self.path}: {exc}")
                    continue
                cached[(row["owner"], row["repo"])] = row.get("readme")
        return cached

    def append(self, rows: Iterable[dict]) -> int:
        """Add rows (``owner``, ``repo``, ``readme``); returns how many."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with self.path.open("a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                count += 1
        return count

    def readmes(self, repos: Iterable[Repo]) -> Dict[Repo, Optional[str]]:
        """README per repository, fetching the ones not cached yet."""
        wanted = set(repos)
        cached = self.load()
        todo = sorted(
            repo
            for repo in wanted
            if repo not in cached or (self.refetch_missing and cached[repo] is None)
        )
        logger.info(
            f"READMEs: {len(wanted) - len(todo)} cached, {len(todo)} to fetch"
            + ("" if self.fetch else " (read-only: left without README)")
        )
        if todo and self.fetch:
            self._fetch(todo, cached)
        return {repo: cached.get(repo) for repo in wanted}

    def _fetch(self, todo: list, cached: Dict[Repo, Optional[str]]) -> None:
        fetch = self.fetch
        assert fetch is not None

        def one(repo: Repo) -> dict:
            owner, name = repo
            return {
                "owner": owner,
                "repo": name,
                "readme": fetch(owner, name),
                "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }

        self.path.parent.mkdir(parents=True, exist_ok=True)
        found = 0
        with (
            self.path.open("a", encoding="utf-8") as handle,
            ThreadPoolExecutor(max_workers=max(1, self.workers)) as pool,
        ):
            futures = [pool.submit(one, repo) for repo in todo]
            for n, future in enumerate(as_completed(futures), start=1):
                row = future.result()
                cached[(row["owner"], row["repo"])] = row["readme"]
                found += row["readme"] is not None
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                handle.flush()
                if n % 100 == 0 or n == len(todo):
                    logger.info(f"READMEs fetched: {n}/{len(todo)} ({found} found)")
