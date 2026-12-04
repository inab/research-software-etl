from application.services.semantic_search.search_index import (
    FILTER_FIELDS,
    KIND_DESCRIPTION,
    KIND_NAME,
    KIND_SYNTHETIC_QUERY,
    description_dense_text,
    description_sparse_text,
    name_points,
    name_sparse_text,
    term_key,
    tool_points,
)


def _tool(**data):
    base = {
        "name": "hapsolo",
        "preferred_label": "HapSolo",
        "label": ["HapSolo", "hapsolo"],
        "type": ["cmd"],
        "source": ["github", "biotools", "bioconda_recipes"],
        "description": ["Short one.", "A longer description of haplotig removal."],
        "topics": [{"term": "Sequence assembly"}],
        "operations": [{"term": "Scaffolding"}],
        "input": [{"term": "FASTA"}],
    }
    base.update(data)
    return {"_id": "t1", "data": base}


QUERIES = {
    "tool_id": "t1",
    "status": "generated",
    "queries": ["remove haplotigs from assembly", "purge duplicate contigs"],
    "prompt_version": "2",
    "model": "Qwen3.6-27B",
}


def test_dense_text_uses_name_longest_description_and_edam_terms():
    text = description_dense_text(_tool()["data"])
    assert text.splitlines() == [
        "HapSolo: A longer description of haplotig removal.",
        "Topics: Sequence assembly.",
        "Operations: Scaffolding.",
        "Input: FASTA.",
    ]


def test_sparse_text_has_every_name_and_description():
    text = description_sparse_text(_tool()["data"])
    assert "HapSolo" in text and "Short one." in text
    # Names are deduplicated case-insensitively.
    assert text.lower().count("hapsolo") == 1


def test_points_carry_filter_payload():
    desc, *queries = tool_points(_tool(), QUERIES)
    assert desc.payload["kind"] == KIND_DESCRIPTION
    assert desc.payload["type"] == ["cmd"]
    assert desc.payload["sources"] == ["bioconda_recipes", "biotools", "github"]
    assert desc.payload["tool_id"] == "t1"
    assert desc.sparse_text
    assert [q.payload["kind"] for q in queries] == [KIND_SYNTHETIC_QUERY] * 2
    assert {q.payload["prompt_version"] for q in queries} == {"2"}
    assert all(q.sparse_text is None for q in queries)
    assert queries[0].dense_text == "remove haplotigs from assembly"


def test_points_carry_every_search_filter():
    tool = _tool(
        topics=[{"term": " Sequence assembly"}, {"term": '"Allergy'}],
        output=[{"term": "BAM"}],
        license=[{"name": "MIT", "url": "x"}, {"url": "no name"}],
        tags=["assembly", "assembly", ""],
    )
    desc, *queries = tool_points(tool, QUERIES)
    (name,) = name_points([tool])
    for point in (desc, *queries, name):
        assert set(FILTER_FIELDS) <= set(point.payload)
        # EDAM terms as term_key: trimmed, quote dropped, lowercased.
        assert point.payload["topics"] == ["allergy", "sequence assembly"]
        assert point.payload["operations"] == ["scaffolding"]
        assert point.payload["input"] == ["fasta"]
        assert point.payload["output"] == ["bam"]
        assert point.payload["license"] == ["MIT"]
        assert point.payload["tags"] == ["assembly"]


def test_missing_filter_fields_are_empty_lists():
    (desc,) = tool_points({"_id": "t2", "data": {"name": "x", "license": None}})
    for key in FILTER_FIELDS:
        assert desc.payload[key] == []


def test_term_key():
    assert term_key(' "Allergy ') == "allergy"


def test_point_ids_and_hashes_are_stable_across_list_order():
    a = tool_points(_tool(), QUERIES)
    shuffled = _tool(
        source=["bioconda_recipes", "github", "biotools"],
        description=["A longer description of haplotig removal.", "Short one."],
    )
    b = tool_points(shuffled, {**QUERIES, "queries": QUERIES["queries"][::-1]})
    by_id = {p.id: p for p in b}
    for point in a:
        assert by_id[point.id].text_hash == point.text_hash
        assert by_id[point.id].payload_hash == point.payload_hash


def test_payload_change_keeps_text_hash():
    before = tool_points(_tool())[0]
    after = tool_points(_tool(type=["cmd", "lib"]))[0]
    assert before.id == after.id
    assert before.text_hash == after.text_hash
    assert before.payload_hash != after.payload_hash


def test_insufficient_queries_add_no_points():
    points = tool_points(_tool(), {**QUERIES, "status": "insufficient"})
    assert [p.payload["kind"] for p in points] == [KIND_DESCRIPTION]


def test_name_text_is_name_and_labels_only():
    data = _tool(label=["HapSolo", "hapsolo", "Hap Solo"], other_names=["hs"])["data"]
    # Not other_names, not preferred_label; deduplicated case-insensitively.
    assert name_sparse_text(data).splitlines() == ["hapsolo", "Hap Solo"]


def test_name_points_are_sparse_only_and_skip_nameless_tools():
    nameless = {"_id": "t2", "data": {"type": ["cmd"]}}
    (point,) = name_points([_tool(), nameless])
    assert point.payload["kind"] == KIND_NAME
    assert point.payload["tool_id"] == "t1"
    assert point.dense_text == "" and point.sparse_text == "hapsolo"
