import json

from infrastructure.storage.readme_cache import ReadmeCache


class Fetcher:
    def __init__(self, texts):
        self.texts = texts
        self.calls = []

    def __call__(self, owner, repo):
        self.calls.append((owner, repo))
        return self.texts.get(f"{owner}/{repo}")


def _rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_fetches_only_what_is_not_cached_and_appends_it(tmp_path):
    path = tmp_path / "readmes.jsonl"
    ReadmeCache(path).append([{"owner": "a", "repo": "x", "readme": "cached"}])
    fetch = Fetcher({"a/y": "fetched"})

    got = ReadmeCache(path, fetch).readmes([("a", "x"), ("a", "y"), ("a", "z")])

    assert got == {("a", "x"): "cached", ("a", "y"): "fetched", ("a", "z"): None}
    assert sorted(fetch.calls) == [("a", "y"), ("a", "z")]
    assert {(r["owner"], r["repo"]) for r in _rows(path)} == {
        ("a", "x"),
        ("a", "y"),
        ("a", "z"),
    }


def test_missing_readmes_are_cached_until_refetch_is_asked(tmp_path):
    path = tmp_path / "readmes.jsonl"
    ReadmeCache(path, Fetcher({})).readmes([("a", "z")])

    fetch = Fetcher({"a/z": "now there"})
    assert ReadmeCache(path, fetch).readmes([("a", "z")]) == {("a", "z"): None}
    assert fetch.calls == []

    got = ReadmeCache(path, fetch, refetch_missing=True).readmes([("a", "z")])
    assert got == {("a", "z"): "now there"}
    # The later row wins on the next load.
    assert ReadmeCache(path).readmes([("a", "z")]) == {("a", "z"): "now there"}


def test_read_only_cache_fetches_nothing(tmp_path):
    assert ReadmeCache(tmp_path / "none.jsonl").readmes([("a", "x")]) == {
        ("a", "x"): None
    }
