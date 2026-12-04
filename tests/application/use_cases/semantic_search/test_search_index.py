from application.use_cases.semantic_search.search_index import (
    build_name_index,
    build_search_index,
)
from tests.fakes import FakeDatabaseAdapter, fake_repos


class FakeEmbedder:
    dimension = 3

    def __init__(self):
        self.calls = []

    def __call__(self, texts):
        self.calls.append(list(texts))
        return [[1.0, 0.0, 0.0] for _ in texts]


class FakeIndex:
    def __init__(self):
        self.points = {}
        self.dimension = None

    def ensure_collection(self, dimension, recreate=False):
        if recreate:
            self.points = {}
        self.dimension = dimension

    def hashes(self):
        return {
            pid: (p["payload"]["text_hash"], p["payload"]["payload_hash"])
            for pid, p in self.points.items()
        }

    def upsert(self, points, vectors):
        for point, vector in zip(points, vectors or [None] * len(points)):
            self.points[point.id] = {
                "payload": dict(point.payload),
                "dense": vector,
                "sparse_text": point.sparse_text,
            }

    def set_payloads(self, points):
        for point in points:
            self.points[point.id]["payload"] = dict(point.payload)

    def delete(self, ids):
        for pid in ids:
            del self.points[pid]


def _tool(tool_id, description, type_="cmd"):
    return {
        "_id": tool_id,
        "data": {
            "name": tool_id,
            "type": [type_],
            "source": ["biotools"],
            "description": [description],
        },
    }


def _queries(tool_id, *queries):
    return {
        "tool_id": tool_id,
        "status": "generated",
        "queries": list(queries),
        "prompt_version": "2",
        "model": "m",
    }


def _setup(tools, queries):
    db = FakeDatabaseAdapter({"tools": tools, "semantic_search": queries})
    return db, fake_repos(db, tools=True, semantic_search=True)


def _kinds(index):
    return sorted(p["payload"]["kind"] for p in index.points.values())


def test_first_run_indexes_descriptions_and_queries():
    _, repos = _setup(
        [_tool("a", "aligns reads"), _tool("b", "calls variants")],
        [_queries("a", "align short reads", "map reads to genome")],
    )
    index, embedder = FakeIndex(), FakeEmbedder()
    summary = build_search_index(repos, index, embedder)

    assert index.dimension == 3
    assert summary.embedded == 4 and summary.tools == 2
    assert _kinds(index) == ["description"] * 2 + ["synthetic_query"] * 2
    sparse = [p["sparse_text"] for p in index.points.values()]
    assert sum(s is not None for s in sparse) == 2


def test_rerun_is_incremental():
    db, repos = _setup(
        [_tool("a", "aligns reads"), _tool("b", "calls variants")],
        [_queries("a", "align short reads", "map reads to genome")],
    )
    index = FakeIndex()
    build_search_index(repos, index, FakeEmbedder())

    # b's type changes (payload only), a loses one query and gains another,
    # and b... stays. A new tool c appears.
    db.collections["tools"]["b"]["data"]["type"] = ["lib"]
    db.insert_one("tools", _tool("c", "assembles genomes"))
    for doc in db.collections["semantic_search"].values():
        doc["queries"] = ["align short reads", "align long reads"]

    embedder = FakeEmbedder()
    summary = build_search_index(repos, index, embedder)

    assert sorted(t for call in embedder.calls for t in call) == [
        "align long reads",
        "c: assembles genomes",
    ]
    assert summary.payload_updated == 1
    assert summary.deleted == 1  # "map reads to genome"
    assert summary.unchanged == 2
    texts = {p["payload"]["text"] for p in index.points.values()}
    assert "map reads to genome" not in texts


def test_retired_tool_points_are_deleted_but_not_on_limited_runs():
    db, repos = _setup(
        [_tool("a", "aligns reads"), _tool("b", "calls variants")],
        [_queries("b", "call snps")],
    )
    index = FakeIndex()
    build_search_index(repos, index, FakeEmbedder())
    del db.collections["tools"]["b"]

    assert build_search_index(repos, index, FakeEmbedder(), limit=1).deleted == 0
    summary = build_search_index(repos, index, FakeEmbedder())
    assert summary.deleted == 2
    assert {p["payload"]["tool_id"] for p in index.points.values()} == {"a"}


def test_dry_run_writes_nothing():
    _, repos = _setup([_tool("a", "aligns reads")], [])
    index, embedder = FakeIndex(), FakeEmbedder()
    summary = build_search_index(repos, index, embedder, dry_run=True)
    assert summary.embedded == 1
    assert index.points == {} and embedder.calls == []


def test_name_index_is_sparse_only_and_incremental():
    db, repos = _setup([_tool("a", "aligns reads"), _tool("b", "calls variants")], [])
    index = FakeIndex()
    summary = build_name_index(repos, index)

    assert index.dimension is None
    assert summary.embedded == 2 and summary.tools == 2
    assert _kinds(index) == ["name"] * 2
    assert all(p["dense"] is None for p in index.points.values())
    assert {p["sparse_text"] for p in index.points.values()} == {"a", "b"}

    db.collections["tools"]["a"]["data"]["label"] = ["Aligner"]
    del db.collections["tools"]["b"]
    summary = build_name_index(repos, index)
    assert (summary.embedded, summary.deleted, summary.unchanged) == (1, 1, 0)
    (point,) = index.points.values()
    assert point["sparse_text"] == "a\nAligner"
