"""
The reindex stage: index staging before promotion, and refuse to let a run
promote a collection the API did not actually index.

The API's response names the collection it indexed. An API predating the
`collection` field ignores it and indexes the live one with a 200, so the stage
trusts that name, not the status code.
"""

import pytest

from adapters.cli.integration.reindex import ReindexError, check_report, reindex
from infrastructure.config import PipelineConfig


def _config() -> PipelineConfig:
    return PipelineConfig(
        tools_collection="tools", tools_staging_collection="tools_next"
    )


def _report(collection, indexes=("_id_", "filter_source", "tools_text_search")):
    return {"tools": {"collection": collection, "indexes": list(indexes)}}


class FakeApi:
    """Records each call; answers with ``report`` or raises ``error``."""

    def __init__(self, report=None, error=None):
        self.report = report
        self.error = error
        self.calls = []

    def ensure_tools_indexes(self, force_text=False, collection=None):
        self.calls.append({"force_text": force_text, "collection": collection})
        if self.error:
            raise self.error
        return self.report


def test_staging_mode_names_the_staging_collection():
    api = FakeApi(report=_report("tools_next"))
    assert reindex(_config(), api, staging=True) == 0
    assert api.calls == [{"force_text": False, "collection": "tools_next"}]


def test_live_mode_sends_no_collection():
    # Keeps the call identical to what an older API understands.
    api = FakeApi(report=_report("tools"))
    assert reindex(_config(), api) == 0
    assert api.calls == [{"force_text": False, "collection": None}]


def test_staging_failure_exits_non_zero_so_promote_never_runs():
    api = FakeApi(error=RuntimeError("503 Service Unavailable"))
    assert reindex(_config(), api, staging=True) == 1


def test_api_that_indexed_the_live_collection_fails_staging_mode():
    # What an API predating the `collection` field does: 200, live collection.
    api = FakeApi(report=_report("tools"))
    assert reindex(_config(), api, staging=True) == 1


def test_live_failure_only_warns():
    # The collection is already live; failing the run would not help it.
    api = FakeApi(error=RuntimeError("503 Service Unavailable"))
    assert reindex(_config(), api) == 0


def test_report_with_only_the_id_index_is_rejected():
    with pytest.raises(ReindexError, match="no indexes"):
        check_report(_report("tools_next", indexes=["_id_"]), "tools_next")


def test_report_for_another_collection_is_rejected():
    with pytest.raises(ReindexError, match="indexed 'tools'"):
        check_report(_report("tools"), "tools_next")
