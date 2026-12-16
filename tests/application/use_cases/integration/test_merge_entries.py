"""
Merging used to be untestable offline: it fetched every entry id straight from
a live pretoolsDev via the mongo singleton, and the test had to patch save_entry
out to avoid inserting real documents into the tools collection. Both
collections are injected now, so the whole stage runs against an in-memory
database and the writes can be *asserted* rather than suppressed.
"""

import copy
import json

import pytest

from application.use_cases.integration.merge_entries import (
    collect_source_ids,
    convert_to_multi_type_instance,
    entry_groups,
    fetch_entry_from_db,
    merge_and_save_blocks,
    select_preferred,
)
from tests.fakes import FakeDatabaseAdapter, fake_repos

BLOCKS_FILE = (
    "tests/application/use_cases/integration/data/disambiguated_blocks_2.jsonl"
)


def _pretools_entry(entry_id: str) -> dict:
    source, name, type_, version = entry_id.split("/")
    return {
        "_id": entry_id,
        "data": {
            "name": name,
            "type": None if type_ == "None" else type_,
            "version": [] if version == "None" else [version],
            "source": [source],
        },
    }


def _entry_ids_in(blocks_file: str) -> set[str]:
    ids: set[str] = set()
    with open(blocks_file) as handle:
        for line in handle:
            if not line.strip():
                continue
            for block in json.loads(line).values():
                for group in ("merged_entries", "unmerged_entries"):
                    ids.update(block.get(group) or [])
    return ids


@pytest.fixture
def repos():
    db = FakeDatabaseAdapter(
        {"pretools": [_pretools_entry(i) for i in _entry_ids_in(BLOCKS_FILE)]}
    )
    return fake_repos(db, pretools=True, tools=True, tools_staging=True)


def test_merge_and_save_blocks(repos):
    summary = merge_and_save_blocks(BLOCKS_FILE, repos)

    assert summary["N"] == 6
    assert summary["n_processed"] == 4
    # 5 from resolved blocks; the pending `ale` block adds its undisputed core and
    # its one disputed entry, the unclear `mapca` block its core.
    assert summary["n_inserted_entries"] == 8
    assert summary["n_kept_unmerged_entries"] == 3
    assert summary["n_pending"] == 1
    assert summary["n_unclear"] == 1
    assert summary["n_unknown_resolution"] == 0


def test_merged_entries_are_written_to_the_staging_collection(repos):
    merge_and_save_blocks(BLOCKS_FILE, repos)

    written = repos.tools_staging.get_all()

    assert (
        repos.tools.get_all() == []
    ), "the live collection is untouched until promotion"
    assert len(written) == 8, "one document per inserted entry"
    # A block waiting on a curator keeps its entries, the disputed one apart.
    sources = [sorted(entry["source"]) for entry in written]
    assert (
        sorted(
            [
                "bioconda_recipes/ale/cmd/20180904",
                "bioconda_recipes/ale-core/cmd/20220503",
                "github/ALE/None/None",
            ]
        )
        in sources
    )
    assert ["biotools/ale/cmd/None"] in sources


def test_a_merged_entry_records_the_ids_it_came_from(repos):
    merge_and_save_blocks(BLOCKS_FILE, repos)

    single = next(
        entry
        for entry in repos.tools_staging.get_all()
        if entry["data"]["name"] == "1000genomes_vcf2ped"
    )

    assert single["source"] == ["biotools/1000genomes_vcf2ped/web/1"]
    assert single["data"]["type"] == ["web"]


def _source_record(entry_id, updated_at, labels, descriptions):
    return {
        "_id": entry_id,
        "last_updated_at": updated_at,
        "data": {
            "name": entry_id.split("/")[1],
            "label": labels,
            "type": "cmd",
            "description": descriptions,
        },
    }


def _prefer(records):
    instances = [convert_to_multi_type_instance(copy.deepcopy(r)) for r in records]
    return select_preferred(records, instances)


def test_preferred_picks_the_most_recently_updated_record():
    records = [
        _source_record(
            "a/tool/cmd/1", "2025-01-01T00:00:00", ["Old Label"], ["old desc"]
        ),
        _source_record(
            "b/tool/cmd/1", "2025-06-01T00:00:00", ["New Label"], ["new desc"]
        ),
    ]

    label, description = _prefer(records)

    assert label == "New Label"
    # The instance model capitalizes and dots descriptions; preferred mirrors that.
    assert description == "New desc."


def test_preferred_label_and_description_are_chosen_independently():
    # Freshest record has a label but no usable description; the description must
    # fall back to the older record rather than coming out empty.
    records = [
        _source_record(
            "a/tool/cmd/1", "2025-01-01T00:00:00", ["Old Label"], ["real desc"]
        ),
        _source_record("b/tool/cmd/1", "2025-06-01T00:00:00", ["New Label"], []),
    ]

    label, description = _prefer(records)

    assert label == "New Label"
    assert description == "Real desc."


def test_fetch_entry_from_db(repos):
    entry = fetch_entry_from_db("bioconda_recipes/ale/cmd/20180904", repos)

    assert entry is not None
    assert entry["_id"] == "bioconda_recipes/ale/cmd/20180904"
    assert "data" in entry


def test_fetch_entry_from_db_returns_none_when_absent(repos):
    assert fetch_entry_from_db("nope/nope/cmd/1", repos) is None


# --- blocks still waiting on a decision ---------------------------------------


def _block(resolution, merged=(), unmerged=(), unclear=None):
    block = {
        "resolution": resolution,
        "merged_entries": list(merged),
        "unmerged_entries": list(unmerged),
    }
    if unclear is not None:
        block["unclear_entries"] = list(unclear)
    return block


@pytest.mark.parametrize("resolution", ["manual_review_pending", "llm_skipped"])
def test_a_block_waiting_on_a_decision_keeps_its_entries_apart(resolution):
    """The undisputed core is merged; each disputed entry is a tool of its own."""
    block = _block(
        resolution,
        merged=["biotools/x/cmd/1", "bioconda/x/cmd/1"],
        unmerged=["github/x/cmd/1", "galaxy/x/cmd/1"],
    )

    assert entry_groups("x/cmd", block) == [
        ("x/cmd", ["biotools/x/cmd/1", "bioconda/x/cmd/1"]),
        ("x/cmd#github/x/cmd/1", ["github/x/cmd/1"]),
        ("x/cmd#galaxy/x/cmd/1", ["galaxy/x/cmd/1"]),
    ]


def test_an_unclear_block_keeps_its_unclear_entries_apart():
    block = _block("unclear", merged=["biotools/x/cmd/1"], unclear=["github/x/cmd/1"])

    assert entry_groups("x/cmd", block) == [
        ("x/cmd", ["biotools/x/cmd/1"]),
        ("x/cmd#github/x/cmd/1", ["github/x/cmd/1"]),
    ]


def test_a_partial_unclear_block_is_built():
    """partial_unclear used to match no branch, so the whole block vanished."""
    block = _block(
        "partial_unclear",
        merged=["biotools/x/cmd/1", "bioconda/x/cmd/1"],
        unmerged=["github/x/cmd/1"],
        unclear=["galaxy/x/cmd/1"],
    )

    assert entry_groups("x/cmd", block) == [
        ("x/cmd", ["biotools/x/cmd/1", "bioconda/x/cmd/1"]),
        ("x/cmd#unmerged", ["github/x/cmd/1"]),
        ("x/cmd#galaxy/x/cmd/1", ["galaxy/x/cmd/1"]),
    ]


def test_several_unmerged_entries_of_a_partial_block_are_left_to_the_second_round():
    block = _block(
        "partial",
        merged=["biotools/x/cmd/1"],
        unmerged=["github/x/cmd/1", "galaxy/x/cmd/1"],
    )

    assert entry_groups("x/cmd", block) == [("x/cmd", ["biotools/x/cmd/1"])]


def test_an_unknown_resolution_builds_nothing():
    assert entry_groups("x/cmd", _block("mystery", merged=["biotools/x/cmd/1"])) == []


def test_the_preload_covers_every_entry_that_is_built():
    blocks = {
        "x/cmd": _block(
            "manual_review_pending",
            merged=["biotools/x/cmd/1"],
            unmerged=["github/x/cmd/1"],
        ),
        "y/cmd": _block(
            "partial_unclear", merged=["biotools/y/cmd/1"], unclear=["galaxy/y/cmd/1"]
        ),
    }

    assert collect_source_ids(blocks) == {
        "biotools/x/cmd/1",
        "github/x/cmd/1",
        "biotools/y/cmd/1",
        "galaxy/y/cmd/1",
    }


def test_unresolved_and_unknown_blocks_are_counted(tmp_path):
    ids = ["biotools/x/cmd/1", "github/x/cmd/1", "biotools/y/cmd/1", "biotools/z/cmd/1"]
    blocks_file = tmp_path / "blocks.jsonl"
    blocks_file.write_text(
        "\n".join(
            json.dumps(line)
            for line in [
                {
                    "x/cmd": _block(
                        "llm_skipped",
                        merged=["biotools/x/cmd/1"],
                        unmerged=["github/x/cmd/1"],
                    )
                },
                {"y/cmd": _block("merged", merged=["biotools/y/cmd/1"])},
                {"z/cmd": _block("mystery", merged=["biotools/z/cmd/1"])},
            ]
        )
    )
    repos = fake_repos(
        FakeDatabaseAdapter({"pretools": [_pretools_entry(i) for i in ids]}),
        pretools=True,
        tools=True,
        tools_staging=True,
    )

    summary = merge_and_save_blocks(str(blocks_file), repos)

    assert summary["n_processed"] == 1
    assert summary["n_llm_skipped"] == 1
    assert summary["n_kept_unmerged_entries"] == 2
    assert summary["n_unknown_resolution"] == 1
    assert summary["n_inserted_entries"] == 3
    assert len(repos.tools_staging.get_all()) == 3
