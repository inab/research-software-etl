import json

import pytest

from application.services.semantic_search.synthetic_queries import (
    PROMPT_VERSION,
    README_PROMPT_VERSION,
    build_request,
)
from application.use_cases.semantic_search.synthetic_queries import (
    export_query_requests,
    generate_synthetic_queries,
    import_query_results,
)
from tests.fakes import FakeDatabaseAdapter, FakeGepetoClient, fake_repos

MODEL = "some-model"


def _tool(tool_id, name, description=None, tags=None, repo=None):
    data = {"name": name, "description": [description] if description else []}
    if tags:
        data["tags"] = tags
    if repo:
        data["repository"] = [{"url": f"https://github.com/{repo}"}]
    return {"_id": tool_id, "data": data}


class FakeReadmes:
    def __init__(self, texts):
        self.texts = texts
        self.asked = []

    def readmes(self, repos):
        repos = set(repos)
        self.asked.append(repos)
        return {r: self.texts.get("/".join(r)) for r in repos}


def _answer(*queries):
    return json.dumps({"queries": list(queries)})


def _setup(*tools, stored=()):
    db = FakeDatabaseAdapter({"tools": list(tools), "semantic_search": list(stored)})
    return db, fake_repos(db, tools=True, semantic_search=True)


def _stored(db):
    return {d["tool_id"]: d for d in db.fetch_entries("semantic_search", {})}


ALIGNER = _tool("t1", "aligner", "Aligns short reads to a reference genome.")
TRIMMER = _tool("t2", "trimmer", "Removes adapters from sequencing reads.")
THIN = _tool("t3", "thin")


class TestGenerate:
    def test_stores_one_document_per_tool(self):
        db, repos = _setup(ALIGNER, TRIMMER, THIN)
        client = FakeGepetoClient(
            {
                "Aligns short": _answer("map short reads to a reference genome"),
                "Removes adapters": _answer(),
            }
        )

        summary = generate_synthetic_queries(repos, client, MODEL)

        stored = _stored(db)
        assert stored["t1"]["status"] == "generated"
        assert stored["t1"]["queries"] == ["map short reads to a reference genome"]
        assert stored["t1"]["model"] == MODEL
        assert stored["t1"]["prompt_version"] == PROMPT_VERSION
        assert stored["t1"]["input_hash"] == build_request(ALIGNER).input_hash
        assert stored["t2"]["status"] == "insufficient"
        # Too thin to prompt: stored without asking the LLM.
        assert stored["t3"]["status"] == "insufficient"
        assert len(client.calls) == 2
        assert (summary.generated, summary.insufficient) == (1, 2)
        assert ("tool_id", True) in db.indexes["semantic_search"]

    def test_unchanged_tools_are_not_asked_again(self):
        db, repos = _setup(ALIGNER, THIN)
        generate_synthetic_queries(
            repos, FakeGepetoClient(default=_answer("map reads to genome")), MODEL
        )

        client = FakeGepetoClient(default=_answer("something else entirely here"))
        summary = generate_synthetic_queries(repos, client, MODEL)

        assert client.calls == []
        assert summary.unchanged == 2
        assert _stored(db)["t1"]["queries"] == ["map reads to genome"]

    def test_changed_input_or_force_regenerates(self):
        db, repos = _setup(ALIGNER)
        generate_synthetic_queries(
            repos, FakeGepetoClient(default=_answer("map reads to genome")), MODEL
        )

        db.update_entry("tools", "t1", {"data.description": ["Assembles genomes."]})
        client = FakeGepetoClient(default=_answer("assemble genomes from long reads"))
        generate_synthetic_queries(repos, client, MODEL)
        assert len(client.calls) == 1
        assert _stored(db)["t1"]["queries"] == ["assemble genomes from long reads"]

        forced = FakeGepetoClient(default=_answer("de novo genome assembly tool"))
        generate_synthetic_queries(repos, forced, MODEL, force=True)
        assert len(forced.calls) == 1

    def test_an_old_prompt_version_regenerates(self):
        request = build_request(ALIGNER)
        old = {
            "tool_id": "t1",
            "input_hash": request.input_hash,
            "prompt_version": "0",
            "queries": ["old query from old prompt"],
        }
        db, repos = _setup(ALIGNER, stored=[old])
        client = FakeGepetoClient(default=_answer("map reads to a genome"))

        generate_synthetic_queries(repos, client, MODEL)

        assert len(client.calls) == 1
        assert _stored(db)["t1"]["prompt_version"] == PROMPT_VERSION

    def test_failures_are_not_stored_so_they_are_retried(self):
        db, repos = _setup(ALIGNER, TRIMMER)
        client = FakeGepetoClient(
            {"Aligns short": RuntimeError("504"), "Removes adapters": "not json"}
        )

        summary = generate_synthetic_queries(repos, client, MODEL)

        assert summary.failed == 2
        assert _stored(db) == {}

    def test_retired_tools_are_removed_on_a_full_scope_only(self):
        gone = {"tool_id": "gone", "input_hash": "h", "prompt_version": "1"}
        db, repos = _setup(THIN, stored=[gone])

        generate_synthetic_queries(repos, FakeGepetoClient(), MODEL, tag="Proteomics")
        assert "gone" in _stored(db)

        summary = generate_synthetic_queries(repos, FakeGepetoClient(), MODEL)
        assert "gone" not in _stored(db)
        assert summary.removed == 1

    def test_limit_caps_llm_calls_but_not_the_retired_scan(self):
        gone = {"tool_id": "gone", "input_hash": "h", "prompt_version": "1"}
        db, repos = _setup(ALIGNER, TRIMMER, stored=[gone])
        client = FakeGepetoClient(default=_answer("map reads to genome"))

        summary = generate_synthetic_queries(repos, client, MODEL, limit=1)

        assert len(client.calls) == 1
        assert summary.deferred == 1
        assert "gone" not in _stored(db)

    def test_tag_scope(self):
        tagged = _tool("t9", "tagged", "Quantifies peptides.", tags=["Proteomics"])
        db, repos = _setup(ALIGNER, tagged)
        client = FakeGepetoClient(default=_answer("quantify peptides from spectra"))

        generate_synthetic_queries(repos, client, MODEL, tag="Proteomics")

        assert set(_stored(db)) == {"t9"}

    def test_dry_run_writes_nothing(self, capsys):
        db, repos = _setup(ALIGNER, THIN)
        client = FakeGepetoClient(default=_answer("map reads to genome"))

        generate_synthetic_queries(repos, client, MODEL, dry_run=True)

        assert _stored(db) == {}
        assert "map reads to genome" in capsys.readouterr().out


class TestExportImport:
    def test_round_trip(self):
        db, repos = _setup(ALIGNER, TRIMMER, THIN)

        requests, summary = export_query_requests(repos)

        assert [r["id"] for r in requests] == ["t1", "t2"]
        assert summary.exported == 2
        assert requests[0]["messages"][1]["content"].startswith("Name: aligner")
        # The MN5 job constrains decoding to this schema.
        assert requests[0]["json_schema"]["required"] == ["queries"]
        # The thin tool needs no LLM: stored at export time.
        assert _stored(db)["t3"]["status"] == "insufficient"

        results = [
            {
                **{
                    k: v
                    for k, v in requests[0].items()
                    if k not in ("messages", "json_schema")
                },
                "completion": _answer("map short reads to a reference"),
                "model": "Qwen3-30B",
            },
            {
                **{k: v for k, v in requests[1].items() if k != "messages"},
                "error": "CUDA OOM",
                "model": "Qwen3-30B",
            },
        ]
        summary = import_query_results(repos, results)

        stored = _stored(db)
        assert stored["t1"]["queries"] == ["map short reads to a reference"]
        assert stored["t1"]["model"] == "Qwen3-30B"
        assert "t2" not in stored
        assert (summary.generated, summary.failed) == (1, 1)

        # Answered tools are not exported again; the failed one is.
        again, _ = export_query_requests(repos)
        assert [r["id"] for r in again] == ["t2"]

    def test_results_for_changed_or_retired_tools_are_stale(self):
        db, repos = _setup(ALIGNER, TRIMMER)
        requests, _ = export_query_requests(repos)

        db.update_entry("tools", "t1", {"data.description": ["Something new."]})
        db.collections["tools"].pop("t2")
        results = [
            {**r, "completion": _answer("map reads to genome"), "model": "m"}
            for r in requests
        ]
        summary = import_query_results(repos, results)

        assert summary.stale == 2
        assert _stored(db) == {}


class TestReadmePromptVersion:
    README = "# Mapper\n\nMaps nanopore reads to plant genomes.\n"
    OWN = _tool("t1", "aligner", "Aligns short reads.", repo="lab/aligner")
    HUB1 = _tool("h1", "hub_a", "Does A with reads.", repo="big/hub")
    HUB2 = _tool("h2", "hub_b", "Does B with reads.", repo="big/hub")

    def _readmes(self):
        return FakeReadmes({"lab/aligner": self.README, "big/hub": "Hub readme."})

    def test_export_adds_the_readme_of_a_sole_unshared_repository(self):
        db, repos = _setup(self.OWN, self.HUB1, self.HUB2, THIN)
        readmes = self._readmes()

        requests, _ = export_query_requests(
            repos, prompt_version=README_PROMPT_VERSION, readmes=readmes
        )

        by_id = {r["id"]: r for r in requests}
        assert readmes.asked == [{("lab", "aligner")}]
        assert "README (excerpt):" in by_id["t1"]["messages"][1]["content"]
        assert "plant genomes" in by_id["t1"]["messages"][1]["content"]
        assert "README" not in by_id["h1"]["messages"][1]["content"]
        assert {r["prompt_version"] for r in requests} == {README_PROMPT_VERSION}
        assert _stored(db)["t3"]["prompt_version"] == README_PROMPT_VERSION

    def test_tag_scope_asks_only_for_tools_in_scope(self):
        tagged = _tool("t9", "x", "Quantifies.", tags=["P"], repo="lab/x")
        _, repos = _setup(self.OWN, tagged)
        readmes = self._readmes()

        export_query_requests(
            repos, tag="P", prompt_version=README_PROMPT_VERSION, readmes=readmes
        )

        assert readmes.asked == [{("lab", "x")}]

    def test_v2_needs_a_readme_source(self):
        _, repos = _setup(self.OWN)
        with pytest.raises(ValueError):
            export_query_requests(repos, prompt_version=README_PROMPT_VERSION)

    def test_round_trip_and_a_v1_document_is_regenerated(self):
        v1 = {
            "tool_id": "t1",
            "input_hash": build_request(self.OWN).input_hash,
            "prompt_version": PROMPT_VERSION,
        }
        db, repos = _setup(self.OWN, stored=[v1])
        requests, _ = export_query_requests(
            repos, prompt_version=README_PROMPT_VERSION, readmes=self._readmes()
        )
        assert [r["id"] for r in requests] == ["t1"]

        results = [
            {**requests[0], "completion": _answer("map nanopore reads to plants")}
        ]
        # Without the READMEs the hash cannot be recomputed: stale, not stored.
        assert import_query_results(repos, results).stale == 1

        summary = import_query_results(repos, results, self._readmes())
        assert summary.generated == 1
        assert _stored(db)["t1"]["prompt_version"] == README_PROMPT_VERSION

        again, _ = export_query_requests(
            repos, prompt_version=README_PROMPT_VERSION, readmes=self._readmes()
        )
        assert again == []

    def test_a_changed_readme_makes_the_result_stale(self):
        _, repos = _setup(self.OWN)
        requests, _ = export_query_requests(
            repos, prompt_version=README_PROMPT_VERSION, readmes=self._readmes()
        )
        results = [{**requests[0], "completion": _answer("map reads to plants")}]

        changed = FakeReadmes({"lab/aligner": "Now about proteins entirely."})
        assert import_query_results(repos, results, changed).stale == 1
