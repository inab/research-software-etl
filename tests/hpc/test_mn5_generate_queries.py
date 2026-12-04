"""
The MN5 batch runner, without a GPU: the vLLM engine is replaced by a stub, so
what is tested is the job logic -- resume, sharding, validation and retries,
context budget, manifest.
"""

import json

from hpc.mn5 import generate_queries as runner

SCHEMA = {"type": "object"}


def _write_requests(path, ids, schema=True):
    with path.open("w") as handle:
        for i in ids:
            row = {
                "id": i,
                "input_hash": f"h{i}",
                "prompt_version": "1",
                "messages": [{"role": "user", "content": f"prompt {i}"}],
            }
            if schema:
                row["json_schema"] = SCHEMA
            handle.write(json.dumps(row) + "\n")


def _rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


class StubEngine:
    """Answers `{"queries": [...]}`; scripted ids answer badly or raise."""

    invalid_until = {}  # id -> first attempt that answers validly
    prompt_len = {}  # id -> token count (default 10)
    calls = []

    def __init__(self, args):
        self.args = args
        self._structured = True
        StubEngine.calls = []

    def versions(self):
        return {"vllm": "stub"}

    def prompt_tokens(self, messages):
        request_id = messages[0]["content"].split()[-1]
        return self.prompt_len.get(request_id, 10)

    def generate(self, requests, attempt):
        StubEngine.calls.append(([r["id"] for r in requests], attempt))
        out = []
        for r in requests:
            if attempt < self.invalid_until.get(r["id"], 0):
                out.append(("Sure! Here are some queries:", 7))
            else:
                out.append((json.dumps({"queries": [f"q {r['id']}"]}), 5))
        return out


def _run(tmp_path, *extra):
    return runner.main(
        [
            "-i",
            str(tmp_path / "req.jsonl"),
            "-o",
            str(tmp_path / "res.jsonl"),
            "--model-path",
            "/gpfs/models/Qwen3.6-27B",
            *extra,
        ],
        engine_factory=StubEngine,
    )


def _reset(**kwargs):
    StubEngine.invalid_until = kwargs.get("invalid_until", {})
    StubEngine.prompt_len = kwargs.get("prompt_len", {})


def test_results_echo_request_fields_without_messages_or_schema(tmp_path):
    _reset()
    _write_requests(tmp_path / "req.jsonl", ["a"])

    _run(tmp_path)

    (row,) = _rows(tmp_path / "res.jsonl")
    assert row == {
        "id": "a",
        "input_hash": "ha",
        "prompt_version": "1",
        "model": "Qwen3.6-27B",
        "attempts": 1,
        "completion": '{"queries": ["q a"]}',
    }


def test_invalid_json_is_retried_with_a_new_attempt_then_recorded(tmp_path):
    _reset(invalid_until={"b": 1, "c": 99})
    _write_requests(tmp_path / "req.jsonl", ["a", "b", "c"])

    _run(tmp_path, "--max-retries", "2")

    rows = {r["id"]: r for r in _rows(tmp_path / "res.jsonl")}
    assert rows["a"]["attempts"] == 1
    assert rows["b"]["attempts"] == 2 and "error" not in rows["b"]
    assert rows["c"]["error"] == runner.INVALID_JSON
    assert rows["c"]["raw_output"] == "Sure! Here are some queries:"
    # Retries only resend what failed, with the attempt number bumping the seed.
    assert StubEngine.calls == [(["a", "b", "c"], 0), (["b", "c"], 1), (["c"], 2)]


def test_without_a_schema_any_non_empty_text_is_accepted(tmp_path):
    _reset(invalid_until={"a": 99})
    _write_requests(tmp_path / "req.jsonl", ["a"], schema=False)

    _run(tmp_path)

    assert "error" not in _rows(tmp_path / "res.jsonl")[0]


def test_prompts_over_the_context_budget_fail_without_sinking_the_chunk(tmp_path):
    _reset(prompt_len={"big": 4000})
    _write_requests(tmp_path / "req.jsonl", ["a", "big"])

    _run(tmp_path, "--max-model-len", "4096", "--max-new-tokens", "384")

    rows = {r["id"]: r for r in _rows(tmp_path / "res.jsonl")}
    assert rows["big"]["error"] == runner.PROMPT_TOO_LONG
    assert "error" not in rows["a"]
    assert StubEngine.calls == [(["a"], 0)]


def test_resume_skips_answered_and_retries_failed(tmp_path):
    _reset(invalid_until={"b": 99})
    _write_requests(tmp_path / "req.jsonl", ["a", "b"])
    _run(tmp_path, "--max-retries", "0")

    _reset()
    _run(tmp_path)

    assert StubEngine.calls == [(["b"], 0)]
    assert runner.done_ids(tmp_path / "res.jsonl") == {"a", "b"}


def test_chunks_are_checkpoints(tmp_path):
    _reset()
    _write_requests(tmp_path / "req.jsonl", list("abcde"))

    _run(tmp_path, "--chunk-size", "2")

    assert [ids for ids, _ in StubEngine.calls] == [["a", "b"], ["c", "d"], ["e"]]


def test_shards_partition_the_input_into_part_files(tmp_path):
    _reset()
    ids = [f"t{i}" for i in range(40)]
    _write_requests(tmp_path / "req.jsonl", ids)

    for shard in ("0", "1"):
        _run(tmp_path, "--num-shards", "2", "--shard-index", shard)

    part0 = {r["id"] for r in _rows(tmp_path / "res.part-000.jsonl")}
    part1 = {r["id"] for r in _rows(tmp_path / "res.part-001.jsonl")}
    assert part0 and part1
    assert part0.isdisjoint(part1)
    assert part0 | part1 == set(ids)


def test_manifest_records_provenance(tmp_path, monkeypatch):
    _reset()
    monkeypatch.setenv("SLURM_JOB_ID", "123")
    _write_requests(tmp_path / "req.jsonl", ["a", "b"])

    _run(tmp_path, "--temperature", "0.6", "--seed", "7")

    manifest = json.loads((tmp_path / "res.manifest.json").read_text())
    assert manifest["model_name"] == "Qwen3.6-27B"
    assert manifest["vllm_version"] == "stub"
    assert manifest["temperature"] == 0.6 and manifest["seed"] == 7
    assert manifest["prompt_versions"] == ["1"]
    assert manifest["slurm_job_id"] == "123"
    assert manifest["records_ok"] == 2
    assert len(manifest["input_sha256"]) == 64


def test_seeds_depend_on_record_and_attempt_only():
    assert runner.request_seed("a", 0, 0) == runner.request_seed("a", 0, 0)
    assert runner.request_seed("a", 0, 0) != runner.request_seed("a", 0, 1)
    assert runner.request_seed("a", 0, 0) != runner.request_seed("b", 0, 0)


def test_a_truncated_last_line_is_ignored(tmp_path):
    path = tmp_path / "res.jsonl"
    path.write_text('{"id": "a", "completion": "x"}\n{"id": "b", "compl')
    assert runner.done_ids(path) == {"a"}
