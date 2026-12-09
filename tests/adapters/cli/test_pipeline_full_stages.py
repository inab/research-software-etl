"""
Stage-ordering guards for the full pipeline.

`license-normalization` rewrites `data.license` in the `tools` collection, which
merge rebuilds from `pretools` every run. Normalizing before merge only
sanitized the previous run's tools, so the stage must run *after* merge. Merge
builds a staging collection that normalization and reindex finish before
`promote` swaps it in, so `/search` never sees an unindexed collection. These
tests pin that ordering and the derived `--from-stage/--until` semantics, which
key off STAGES.index().
"""

from adapters.cli.pipeline_full import (
    STAGES,
    _resolve_selected_stages,
    _targets_staging,
)


def test_license_normalization_runs_after_merge():
    assert STAGES.index("license-normalization") > STAGES.index("merge")


def test_license_normalization_runs_before_fairsoft():
    # FAIR scoring reads the license field, so normalization must precede it.
    assert STAGES.index("license-normalization") < STAGES.index("fairsoft")


def test_from_stage_license_normalization_starts_at_the_post_merge_point():
    selected = _resolve_selected_stages(from_stage="license-normalization")
    # The reorder means --from-stage=license-normalization no longer replays the
    # early stages; it starts at normalization and runs to the end.
    assert selected[0] == "license-normalization"
    assert "merge" not in selected
    assert selected[-1] == STAGES[-1]


def test_until_merge_excludes_license_normalization():
    selected = _resolve_selected_stages(until_stage="merge")
    assert "license-normalization" not in selected
    assert selected[-1] == "merge"


def test_skipping_merge_leaves_license_normalization_selectable():
    # license-normalization is not coupled to merge the way reindex and promote are.
    selected = _resolve_selected_stages(do_merge_to_db=False)
    assert "merge" not in selected
    assert "reindex" not in selected
    assert "promote" not in selected
    assert "license-normalization" in selected


def test_staging_is_finished_before_it_is_promoted():
    # Normalized and indexed while still staging: renameCollection keeps indexes,
    # so the live collection never goes without them.
    order = [STAGES.index(s) for s in ("merge", "license-normalization", "reindex", "promote")]
    assert order == sorted(order)


def test_promote_runs_before_the_stages_that_read_live_tools():
    for stage in ("fairsoft", "stats", "similarity"):
        assert STAGES.index("promote") < STAGES.index(stage)


def test_full_run_targets_staging():
    assert _targets_staging(_resolve_selected_stages())


def test_resume_between_merge_and_promote_targets_staging():
    assert _targets_staging(_resolve_selected_stages(from_stage="reindex"))
    assert _targets_staging(_resolve_selected_stages(until_stage="license-normalization"))


def test_stage_run_alone_targets_live():
    # `--only reindex` is the repair path for a collection promoted without indexes.
    assert not _targets_staging(_resolve_selected_stages(only_stage="reindex"))
    assert not _targets_staging(_resolve_selected_stages(only_stage="license-normalization"))
    assert not _targets_staging(_resolve_selected_stages(do_merge_to_db=False))


def test_no_llm_never_promotes():
    # A --no-llm run leaves undecided conflicts out of staging; swapping that in
    # would drop those tools from the live collection.
    selected = _resolve_selected_stages(no_llm=True)
    assert "promote" not in selected
    assert "merge" in selected
    assert "reindex" in selected
    assert _resolve_selected_stages(only_stage="promote", no_llm=True) == []
