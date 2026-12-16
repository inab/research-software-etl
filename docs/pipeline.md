# Pipeline Stages  

## Overview  

The **Research Software Observatory – Data Pipeline** orchestrates the consolidation, enrichment, and integration of software metadata into analysis-ready datasets consumed by the [Research Software Observatory](https://openebench.bsc.es/observatory/).

![Pipeline overview](pipeline.png)

<p align="center" style="font-size: 15px"><i>
Overview of the main and auxiliary pipelines of the Research Software Observatory.  
Raw data importers are external to this repository and act as upstream inputs.
</i></p>

The pipeline operates downstream of independent importer processes, which periodically collect and normalize metadata from external registries such as **bio.tools**, **Bioconda**, **Galaxy**, and others. These importer components are maintained separately and populate the *raw data layer*, which serves as the entry point of this pipeline.

The pipeline then performs:

- **Normalization and enrichment** of software metadata  
- **Integration and disambiguation** of duplicate records  
- **FAIRsoft score computation** and statistics generation  
- **Auxiliary enrichments** such as publications and service availability  

---

## Execution model

In normal maintenance work, the pipeline is usually executed in one of two ways:

1. **Run the main pipeline until disambiguation**  
   This is the usual option when new identity conflicts may require human review. The pipeline generates the intermediate files, performs automated disambiguation, and creates the outputs needed for manual annotation.

   ```bash
   rsetl run --until disambiguation --tag <TAG>
   ```

2. **Run the full pipeline**  
   This is used when the data can be processed end-to-end, or when no manual curation round is expected.

   ```bash
   rsetl run --tag <TAG>
   ```

After human annotation has been completed and committed, the **latest relevant run should be resumed from the `human_updates` stage**. This reuses the existing run directory and applies the curator decisions before continuing with merge, statistics, and FAIRsoft scoring.

```bash
rsetl run --resume-run latest --from-stage human_updates
```

Alternatively, use the explicit run ID:

```bash
rsetl run --resume-run <RUN_ID> --from-stage human_updates
```

This is important because the human annotations correspond to the conflict files generated in that specific run. Starting a fresh run after annotation may produce different block or conflict identifiers and can make the annotations impossible to apply correctly.

---

## Main pipeline stages

The full pipeline is composed of the following stages, in execution order:

| # | Stage | CLI Module / Script | Description | External Services |
|:-:|:------|:--------------------|:------------|:------------------|
| 1 | **Transformation** | `src.adapters.cli.transformation.transformation` | Loads and normalizes raw metadata from MongoDB sources. Incremental by default (`--updated-within-days`, default 30). | MongoDB |
| 2 | **Grouping / blocking & recovery** | `src.adapters.cli.integration.group_and_recovery` | Groups records into candidate identity blocks using names and repository-like links. | MongoDB |
| — | **Remove OEB metrics** | `scripts/utils/remove_oeb_metrics.py` | Removes redundant OpenEBench metric entries to reduce noise and processing time. | — |
| 3 | **Conflict detection** | `src.adapters.cli.integration.conflict_detection` | Identifies disconnected records within blocks as potential identity conflicts. | — |
| — | **Simplify blocks** | `scripts/utils/simplify_grouped_entries.py` | Reduces block structure to the minimal representation needed downstream. | — |
| — | **JSON to JSONL conversion** | `scripts/utils/json_to_jsonl.py` | Converts conflict and block files into JSONL format. | — |
| 4 | **Disambiguation** | `src.adapters.cli.integration.disambiguation` | Resolves conflicts using heuristics and LLM-based agreement scoring. Opens manual-review issues for conflicts the models disagree on, unless run with `--no-issues`. See [Disambiguation modes & unresolved blocks](#disambiguation-modes-unresolved-blocks). | Gepeto, GitHub, GitLab |
| 5 | **Human updates** | `src.adapters.cli.integration.update_disambiguation_after_human_resolution` | Integrates curator decisions from `human_annotations/` into the disambiguation output. | Git |
| 6 | **Merge** | `src.adapters.cli.integration.merge_entries` | Consolidates resolved records into unified software entries, carrying each tool's `_id` over from the previous run, into the staging collection. Blocks still waiting on a decision are kept, unmerged. See [Tool identity & collection promotion](#tool-identity-collection-promotion) and [What merge builds](#what-merge-builds). | MongoDB |
| 7 | **License normalization** | `src.adapters.cli.post_transformation.normalize_licenses` | Maps license information to standardized SPDX identifiers. Runs **after** merge — it rewrites `data.license` in the staging collection merge just built. | MongoDB |
| 8 | **Reindex** | `src.adapters.cli.integration.reindex` | Asks the Observatory API to build the search/filter indexes on the staging collection, before it goes live. See [Tool indexes & reindexing](#tool-indexes-reindexing). | Observatory API |
| 9 | **Promote** | `src.adapters.cli.integration.promote` | Archives the live `tools` collection and renames the staging one into its place. | MongoDB |
| 10 | **FAIRsoft scoring** | `src.adapters.cli.fair_scores` | Computes FAIRsoft indicators and scores for software entries. Incremental by default (only tools whose `last_updated_at` is within `--updated-within-days`). | MongoDB |
| 11 | **Statistics** | `src.adapters.cli.generate_stats` | Computes descriptive statistics for Observatory dashboards. | MongoDB |
| 12 | **Similarity** | `src.adapters.cli.similarity` | Embeds tool descriptions using `gte-modernbert-base` and precomputes the top-10 nearest neighbours per tool, stored in `similaritiesDev` to power "similar software" recommendations. | MongoDB, HuggingFace (model download) |

!!! note "Stage order"
    License normalization and reindex run **after** merge and **before** promote, so the collection that goes live is already normalized and indexed. FAIRsoft scoring runs **before** statistics. The `STAGES` list in `src/adapters/cli/pipeline_full.py` is the source of truth (`… merge → license-normalization → reindex → promote → fairsoft → stats → similarity`).

!!! note "Incremental by default"
    Transformation and FAIRsoft scoring only process entries changed within the last `--updated-within-days` days (default `30`); pass `--updated-within-days 0` for a full pass. This works because merge only bumps a tool's `last_updated_at` when its content actually changes (see [Tool identity & collection promotion](#tool-identity-collection-promotion)).

---

## Practical maintenance workflow

### Standard run with possible human curation

Use this when you expect some conflicts to require manual review.

```bash
rsetl run --until disambiguation --tag <TAG>
```

Then complete and commit the human annotations.

Once annotation is finished, resume the same run:

```bash
rsetl run --resume-run latest --from-stage human_updates
```

This executes:

- `human_updates`
- `merge`
- `license-normalization`
- `reindex`
- `promote`
- `fairsoft`
- `stats`
- `similarity`

unless one of those stages is skipped with a command-line option. `reindex` and `promote` are skipped automatically when merge is (`--no-merge`).

### Full automatic run

Use this when you want to execute the full pipeline in one pass.

```bash
rsetl run --tag <TAG>
```

### Scheduled run without curation work

Use this for unattended runs that should resolve what the LLM can, but not open GitHub issues for curators.

```bash
rsetl run --no-issues
```

Conflicts the two models disagree on stay `manual_review_pending`, their entries kept unmerged, and the run promotes as usual. To hand them to curators later, run once without the flag. See [Disambiguation modes & unresolved blocks](#disambiguation-modes-unresolved-blocks).

### Resume a specific run

Use this when the run to resume is not the latest one.

```bash
rsetl run --resume-run <RUN_ID> --from-stage human_updates
```

### Run only one stage

Useful for debugging or recomputing a downstream step.

```bash
rsetl run --resume-run <RUN_ID> --only stats
```

---

## Outputs

### Primary outputs

The pipeline produces:

- **Merged software records**, stored in MongoDB. The default target collection is `toolsDev`.
- **Precomputed metrics and FAIRsoft scores**, stored in MongoDB. The default target collection is `computationsDev`.
- **Precomputed similarity scores**, stored in MongoDB. The default target collection is `similaritiesDev`.

All collection names are configurable via `PipelineConfig` (see [Development Guide](development.md) and the environment overrides in the [CLI Reference](cli.md)); the values above are the defaults.

### Run artifacts

Each execution generates a versioned run directory under:

```text
data/integration/runs/<run_id>/
```

Typical contents:

```text
├── grouped_entries.<run_id>.json
├── grouped_entries.no_opeb_metrics.<run_id>.json
├── conflicts.<run_id>.json
├── grouped_entries.simplified.<run_id>.json
├── conflicts.<run_id>.jsonl
├── grouped_entries.simplified.<run_id>.jsonl
├── disambiguation.<run_id>.jsonl
└── manifest.json
```

A `latest` symlink points to the most recent run directory.

The `manifest.json` file records:

- run ID and run directory  
- git short SHA  
- created and last-updated timestamps  
- paths to generated files  
- selected and executed stages  
- latest execution options  
- masked environment configuration  
- execution history for resumed runs  

---

## Disambiguation modes & unresolved blocks

### How a conflict is decided

Conflict detection splits a block into **remaining** entries (connected to each other) and **disconnected** ones. Disambiguation compares each disconnected entry with the remaining ones, one **pair** at a time:

1. **Cached decision.** If `pair_decisions.jsonl` already holds a decision for the pair (from a curator or an earlier LLM verdict), it is reused. Curator decisions take precedence over LLM ones.
2. **Agreement proxy.** Otherwise the pair is sent to two different Gepeto models, `GEPETO_MODEL_A` and `GEPETO_MODEL_B` (default `glm5.3-fp8` and `Qwen3.8-27B`). If they agree, the verdict (`same` / `different`) is appended to `pair_decisions.jsonl` and the pair is settled for good.
3. **Disagreement.** If they disagree, a curator is needed. In a normal run a conflict file is committed and a GitHub issue opened, and the block is recorded as `manual_review_pending` with the issue URL in its notes. The **human updates** stage later reads curators' decisions from `human_conflicts_log.jsonl`, by issue URL, and resolves the block.

If neither model returns a verdict (usually a Gepeto outage or a model id it no longer serves), the conflict counts as an error and is retried on the next run; no issue is opened.

### Modes

The disambiguation stage has three switches, for runs that must not call the LLM or must not create curation work:

| | Normal | `--no-issues` | `--no-llm` | `--dry-run-disambiguation` |
|:--|:--|:--|:--|:--|
| Reuses cached pair decisions | yes | yes | yes | yes |
| Calls Gepeto for new pairs | yes | yes | **no** | yes |
| Saves agreed verdicts to `pair_decisions.jsonl` | yes | yes | — | yes |
| On disagreement | conflict file + GitHub issue; block `manual_review_pending` | **no file, no issue**; block `manual_review_pending`, `issue_created: false` | — (block `llm_skipped` if any pair is undecided) | no file, no issue; block **not recorded**, re-asked in every second round |
| Entries of undecided blocks | kept, unmerged | kept, unmerged | kept, unmerged | **missing** from the collection |
| `promote` runs | yes | yes | **no** | yes |
| Use it for | runs curators will follow up | scheduled runs | no Gepeto access | testing only |

`--no-issues` and `--no-llm` are available on `rsetl run` and on the disambiguation module itself; `rsetl run --dry-run-disambiguation` passes `--dry-run` to it.

!!! warning "`--dry-run-disambiguation` is not a scheduling mode"
    It writes no record for a conflict the models disagree on, so the stage treats it as unresolved and asks the models again in each of up to five second rounds, and merge never sees the block. Use `--no-issues` when the goal is only to avoid opening issues.

### Resuming without the flag

Records left by `--no-issues` and `--no-llm` are provisional. When the disambiguation stage runs **without** the flag that wrote them, over the same run directory or a later run, it discards them on load and decides the block again:

- an `llm_skipped` block is sent to the LLM;
- a `manual_review_pending` block with `issue_created: false` is asked again, and if the models still disagree, its conflict file and GitHub issue are opened.

Pairs already decided are not asked again: their verdicts are in `pair_decisions.jsonl`. The **human updates** stage skips blocks pending without an issue, as there is no curator decision to look up, and reports how many there were (`Total conflicts pending without an issue (--no-issues)`).

### What merge builds

Merge turns each disambiguated block into one or more tools, according to its `resolution` (`entry_groups` in `src/application/use_cases/integration/merge_entries.py`):

| Resolution | Tools built |
|:--|:--|
| `no_conflict`, `merged` | One tool from `merged_entries`. |
| `partial` | One tool from `merged_entries`, plus one from `unmerged_entries` when it holds a single entry. Several unmerged entries are sent to a second disambiguation round, which writes blocks of their own. |
| `partial_unclear` | As `partial`, plus one tool per entry in `unclear_entries`. |
| `manual_review_pending`, `unclear`, `llm_skipped` | **Waiting on a decision.** The undisputed `merged_entries` as one tool, and **each disputed entry as a tool of its own**. |
| anything else | Nothing. Logged as a warning and counted as `Unknown resolution`. |

Blocks waiting on a decision are kept rather than dropped because the run replaces the live collection: a dropped block would take its tools off the Observatory, and retire their ids, for as long as the decision is owed. Kept apart, a disputed entry may show as a possible duplicate until it is decided; the run that has the decision merges it, and [identity carry-over](#tool-identity-collection-promotion) keeps the surviving tool's id.

The merge summary reports both kinds of block (illustrative numbers):

```text
Iterated over 1000 blocks.
 |
 |-- Resolved: 960 blocks.
 |
 |-- Waiting on a decision: 40 blocks, entries kept unmerged.
 |    |
 |    '-- For human review: 30
 |    |
 |    '-- Unclear for human: 2
 |    |
 |    '-- Skipped, need the LLM (--no-llm): 8
 |
 '-- Inserted 1052 entries in db (81 from blocks waiting on a decision).
```

---

## Tool identity & collection promotion

A tool's `_id` must **outlive the run that produced it**: FAIR scores upsert on `computationsDev.createdFrom = [str(tool._id)]`, and the front-end looks tools up by `similaritiesDev.tool_id`. If merge minted a fresh `_id` every run, all of those references would go stale.

**Identity carry-over.** A tool's lineage is its `source` list — the pretools entries it was merged from. Each newly merged tool inherits the `_id` of the previous tool it shares the most lineage with. When several tools collapse into one, the **oldest** id survives; when one tool splits, the **dominant** successor keeps it. The assignment is pure and does not depend on iteration order (`src/application/services/integration/tool_identity.py`).

**Staging and promotion.** Because the new entries inherit from the live collection, merge cannot write into it directly. Instead:

1. Merge builds into a **staging** collection (`toolsDev_next`).
2. `finalize_run` **archives** the live collection as `toolsDev_archive_<run_id>` and **promotes** staging in its place — two atomic renames.
3. Archive retention keeps only the newest `tools_archive_keep` archives (default `2`, env `TOOLS_ARCHIVE_KEEP`) and drops the rest, so archives don't accumulate one per run.

Use `--no-promote` on the merge stage to build staging **without** swapping it in. To reverse a promotion, run:

```bash
rsetl rollback <run_id>
```

**The number to watch** is `contested`. The merge stage prints `preserved / new / retired / contested`; `contested` counts tools where the oldest ancestor won over one that shared more lineage. On a healthy run it should be near zero — if it isn't, the id-ordering in `tool_identity.py` deserves a second look.

---

## Tool indexes & reindexing

Merge builds the staging collection with plain inserts, so it has **only its `_id` index**. Promoted like that, it would break the API's `/search` (`text index required for $text query`) and turn filtered searches into collection scans.

MongoDB's `renameCollection` keeps a collection's indexes, so the pipeline indexes staging **before** promoting it: `merge → license-normalization → reindex → promote`. The live collection keeps serving, indexed, until the swap, and the collection swapped in is already indexed. Only the millisecond gap between the promote stage's two renames remains.

The index *definitions* live in the API repository (they encode its query shapes and a collation the search route must match), so the pipeline does not own them. The **reindex** stage POSTs to the API's admin reindex endpoint via `ObservatoryApiClient`, naming the staging collection, and the API builds them. The API accepts only its `TOOLS` collection and `TOOLS` + `_next`, and only if it exists, so the pipeline's staging collection name must follow that rule.

Failure rules:

- A missing `OBSERVATORY_ADMIN_TOKEN` is checked **before** merge runs.
- A reindex of staging that fails, or whose response names a different collection (an API too old to know the `collection` field indexes the live one instead), **fails the run before promote**. The live collection is left as it was; fix the cause and resume with `rsetl run --resume-run <run_id> --from-stage reindex`.
- `rsetl run --only reindex` indexes the **live** collection, as a repair. There, an API failure only **warns and exits 0**: the collection is already live, and the API re-ensures its indexes on the next restart.

Rollback (`rsetl rollback <run_id>`) needs no reindex: it restores the archive, indexes and all.

---

## Unattended scheduling

!!! note "How the VM actually runs this"
    In the production VM deployment the pipeline runs as a Docker container triggered by **host cron**, not by the in-process scheduler below — see the [Deployment guide](deployment.md). The APScheduler runner described here is the optional, self-contained alternative for environments without an external scheduler. Both use the same two-phase model.

The pipeline can run on a schedule via an optional APScheduler-based runner (`src/adapters/scheduler/`). Because the **human updates** stage requires curators to review GitHub issues and record decisions as Git annotations, automation uses a **two-phase** model:

- **Phase A — automated (on a fixed cadence).** Every stage except **human updates**, which is skipped; the last set of curator decisions already in the repo is used implicitly by merge. This is a single command:

  ```bash
  rsetl run --no-human-updates
  ```

  Add `--no-issues` if the scheduled runs should not open GitHub issues either; conflicts the models disagree on then wait, unmerged, until a run without the flag (see [Disambiguation modes & unresolved blocks](#disambiguation-modes-unresolved-blocks)).

- **Phase B — curator-triggered.** After curators close the open GitHub issues, apply their decisions and continue:

  ```bash
  rsetl run --only human_updates
  rsetl run --from-stage merge
  ```

The scheduler runs two jobs, each with a configurable crontab string:

| Job | Config field (env var) | Default |
|-----|------------------------|---------|
| `full_pipeline` (Phase A) | `full_pipeline_cron` (`FULL_PIPELINE_CRON`) | `0 1 * * mon,thu` (twice weekly, 01:00 UTC) |
| `publication_enrichment` | `publication_enrichment_cron` (`PUBLICATION_ENRICHMENT_CRON`) | `0 3 * * sun` (weekly, Sun 03:00 UTC) |

Both jobs register with `max_instances=1` (two runs must never overlap — they both promote into the live collection). See the [CLI Reference](cli.md#rsetl-scheduler) for `rsetl scheduler start` / `run-now`.

---

## Auxiliary pipelines

Auxiliary pipelines run independently from the main integration workflow.

### Publications enrichment

| Field | Value |
|------|------|
| CLI | `rsetl enrich-publications` |
| Module | `adapters.cli.enrich_publications` |
| Description | Enriches publication metadata, citation counts, and cited-by counts using Europe PMC. |
| Output | Updates the MongoDB publication collection, `publicationsMetadataDev` by default, and optionally writes a JSONL cache. |
| External services | Europe PMC API |

For each publication the enrichment fetches:

- **Metadata** — title, abstract, authors, journal, year, PMID, and source identifier.
- **`citations`** — publications that cite this paper, grouped by year, sourced from the Europe PMC [`/{source}/{id}/citations`](https://europepmc.org/RestfulWebService) endpoint.
- **`citedBy`** — same dataset as `citations`, stored under a dedicated field for downstream consumers that distinguish between outgoing and incoming citation relationships.

Both `citations` and `citedBy` are stored as a list with a single entry of the form:

```json
[
  {
    "source": "Europe PMC",
    "count": {
      "2020": 3,
      "2021": 7,
      "total": 10
    }
  }
]
```

Examples:

```bash
rsetl enrich-publications --limit 100
rsetl enrich-publications --progress-every 100
rsetl enrich-publications --no-update-db
rsetl enrich-publications --no-skip-existing-europe-pmc-citations
```

### Web availability

| Field | Value |
|------|------|
| CLI | `rsetl run-webavailability` |
| Module | `adapters.cli.web_availability` |
| Description | Checks availability of tool URLs and web services. |
| Output | Updates the MongoDB collection used for service availability dashboards. |
| External services | HTTP endpoints |

Example:

```bash
rsetl run-webavailability
```

### Semantic search

Semantic search needs two steps, run after the main pipeline. Neither is part of `rsetl run`.

| Step | CLI | Output |
|------|------|------|
| Synthetic queries | `rsetl synthetic-queries` | LLM-written example searches for each tool, in the MongoDB collection `semantic_search` |
| Vector index | `rsetl search-index` | Qdrant collection `tool_search`, for hybrid search (dense embeddings + BM25) |

Queries are generated through Gepeto from each tool's metadata and GitHub README.

Both steps are incremental: only new or changed tools are processed.

```bash
rsetl synthetic-queries generate
rsetl search-index
```

See [search-eval](https://github.com/EvaMart/search-eval) for an explanation and evaluation of the semantic search.

---

## Notes for maintainers

- The pipeline is stage-driven and resumable.
- Use `--until disambiguation` when a human annotation round is expected.
- After human annotation, resume the same run from `human_updates`; do not start a fresh run for the annotation integration step.
- Use `rsetl runs list` and `rsetl runs latest` to identify available runs.
- Use `--only` for targeted recomputation of individual stages.
- Use `--dry-run-disambiguation` to test the disambiguation stage without creating conflict files or GitHub issues.
- Use `--no-issues` for runs that should disambiguate with the LLM but not open issues for curators; disagreements stay pending, their entries unmerged. See [Disambiguation modes & unresolved blocks](#disambiguation-modes-unresolved-blocks).
- See [CLI Reference](cli.md) for all available command-line options.
- See [Development Guide](development.md) for extending or customizing stages.
