# CLI Reference

## Commands

### `rsetl run`

Run the full ETL/integration pipeline, a partial pipeline, a single stage, or resume an existing run.

**Options**

* `--tag TEXT` — append a tag to the generated run ID.
* `--resume-run TEXT` — resume an existing run by run ID or run directory path.
* `--no-merge` — skip the `merge` stage.
* `--no-human-updates` — skip the `human_updates` stage.
* `--remove-opeb-metrics` — disable removal of OEB metrics.
* `--dry-run-disambiguation` — run disambiguation without creating conflict files or GitHub issues. Conflicts the models disagree on are re-asked every round and left out of merge, so this is for testing only.
* `--no-issues` — disambiguate with the LLM as usual, but open no conflict files or GitHub issues for curators. A conflict the models disagree on is recorded as `manual_review_pending` (with `issue_created: false`) and merge keeps its entries unmerged. A later run without the flag opens the issues. Use this for scheduled runs that should not create curation work.
* `--no-llm` — do not call the LLM. Conflicts without a cached decision are recorded as `llm_skipped`, their entries kept unmerged, and `promote` is not run.
* `--from-stage STAGE` — start the pipeline from this stage.
* `--until STAGE` — run the pipeline until this stage, inclusive.
* `--only STAGE` — run only one stage.
* `--updated-within-days N` — transformation only processes raw entries updated within the last N days (default: `30`). Use `0` for a full re-transform. FAIRsoft scoring uses the same window over tools' `last_updated_at`.
* `--python-exe PATH` — Python executable for subprocesses. Default: `python`.
* `--workdir PATH` — working directory. Default: `.`.
* `--runs-root PATH` — root folder for run outputs. Default: `data/integration/runs`.

**Stages**

The pipeline supports the following stage names, in execution order:

* `transformation`
* `grouping`
* `remove_opeb_metrics`
* `conflict_detection`
* `simplify_blocks`
* `json_to_jsonl`
* `disambiguation`
* `human_updates`
* `merge` — builds the new tools into the staging collection; the live one keeps serving.
* `license-normalization` — runs **after** merge; rewrites `data.license` in the staging collection (in the live one when run alone with `--only`).
* `reindex` — has the Observatory API build the search/filter indexes on the staging collection; a failure stops the run before `promote`.
* `promote` — archives the live `tools` collection and renames the staging one, already indexed, into its place.
* `fairsoft`
* `stats`
* `similarity`

**Examples**

```bash
# Standard full run
rsetl run

# Run with a tag
rsetl run --tag 2026Q2

# Run without merging results into the database
rsetl run --tag test-run --no-merge

# Run until disambiguation
rsetl run --until disambiguation --tag pre-human-review

# Scheduled run: LLM disambiguation, no GitHub issues for curators
rsetl run --no-issues

# Run disambiguation in dry-run mode
rsetl run --only disambiguation \
  --resume-run 20260428T090000Z-ab12cd-pre-human-review \
  --dry-run-disambiguation

# Resume an existing run from human updates onward
rsetl run \
  --resume-run 20260428T090000Z-ab12cd-pre-human-review \
  --from-stage human_updates

# Resume an existing run and execute only FAIRsoft scoring
rsetl run \
  --resume-run 20260428T090000Z-ab12cd-pre-human-review \
  --only fairsoft

# (Re)compute similarity scores only
rsetl run --only similarity
```

**Notes**

* `--tag` cannot be used together with `--resume-run`.
* When `--resume-run` is used, the existing run directory and run ID are reused.
* Resumed runs append a new execution record to the existing `manifest.json`.
* When resuming, required input files for the selected stages must already exist.
* The `remove_opeb_metrics`, `human_updates`, and `merge` stages can be skipped with their corresponding options.
* `reindex` and `promote` are coupled to `merge`: they are skipped automatically under `--no-merge`, and a missing `OBSERVATORY_ADMIN_TOKEN` aborts the run **before** merge.
* `rsetl run --only reindex` indexes the **live** collection instead — the repair for a collection that was promoted without indexes.
* `--dry-run-disambiguation`, `--no-issues` and `--no-llm` act on the `disambiguation` stage; `--no-llm` also leaves out `promote`. The [Disambiguation modes](pipeline.md#disambiguation-modes-unresolved-blocks) table compares them.
* Merge never drops a block that waits on a decision (`manual_review_pending`, `unclear`, `llm_skipped`): its undisputed entries become one tool, and each disputed entry a tool of its own, until a decision merges them. See [What merge builds](pipeline.md#what-merge-builds).

---

### `rsetl run-transformation`

Run only the transformation step.

This command executes transformation independently and creates a versioned run directory with provenance metadata.

**Options**

* `--tag TEXT` — append a tag to the generated run ID.
* `--sources TEXT` — sources passed to the transformation step. Default: `all`.
* `--python-exe PATH` — Python executable for subprocesses. Default: `python`.
* `--workdir PATH` — working directory. Default: `.`.
* `--runs-root PATH` — root folder for run outputs. Default: `data/integration/runs`.

**Examples**

```bash
# Run transformation with default sources
rsetl run-transformation

# Run transformation with a custom tag
rsetl run-transformation --tag test1

# Run transformation for selected sources
rsetl run-transformation --sources biotools

# Use a custom output directory
rsetl run-transformation --runs-root /data/rso/runs
```

---

### `rsetl enrich-publications`

Enrich publication metadata and citation counts using Europe PMC.

This command delegates to the publication enrichment adapter and can update MongoDB, write a JSONL cache, or run in inspection/dry-run modes depending on the options passed.

**Options**

* `--collection TEXT` — MongoDB collection name. Default: `publicationsMetadataDev`.
* `--jsonl-path PATH` — path to the JSONL cache/output file. Default: `data/cache/publications_enrichment.jsonl`.
* `--progress-every N` — print progress every N processed documents. Default: `1000`.
* `--limit N` — maximum number of documents to process.
* `--no-skip-seen` — do not skip DOIs already present in the JSONL file.
* `--no-skip-existing-europe-pmc-citations` — process records even if they already contain Europe PMC citations.
* `--no-write-cache` — do not append results to the JSONL file.
* `--no-update-db` — do not update MongoDB.
* `--dry-run` — show configuration and exit without running enrichment.

**Examples**

```bash
# Run publication enrichment with default settings
rsetl enrich-publications

# Process only 100 records
rsetl enrich-publications --limit 100

# Print progress more frequently
rsetl enrich-publications --progress-every 100

# Run enrichment without updating MongoDB
rsetl enrich-publications --no-update-db

# Reprocess records even if Europe PMC citations already exist
rsetl enrich-publications --no-skip-existing-europe-pmc-citations

# Check the effective configuration without running
rsetl enrich-publications --dry-run
```

---

### `rsetl run-webavailability`

Run the daily web availability update and ensure toolsDev URLs exist.

Additional arguments are passed through to the web availability job.

**Example**

```bash
rsetl run-webavailability
```

---

### `rsetl synthetic-queries`

Generate the LLM-written search queries used by semantic search. See [Semantic search](pipeline.md#semantic-search).

**Subcommands**

* `generate` — generate queries through Gepeto, with one call per tool.
* `export` — write the prompts to a JSONL file instead, to run them as an offline batch job.
* `import` — store an offline batch job's results in MongoDB.

**Options for `export` and `generate`**

* `--collections TEXT` — `tools` for every tool, or a tag to process only the tools that carry it. Default: `tools`.
* `--limit N` — process at most N tools that need an LLM call.
* `--force` — regenerate queries that are already up to date, e.g. after switching model.
* `--prompt-version VERSION` — `2` (default) includes the tool's GitHub README; `1` uses its metadata alone.
* `--no-readme-fetch` — use only cached READMEs.
* `--refetch-missing-readmes` — retry repositories cached without a README.

**Other options**

* `export --output PATH` — requests file to write.
* `import --input PATH...` — results file(s) to read.
* `generate --model TEXT` — Gepeto model. Default: `GEPETO_QUERY_MODEL`.
* `generate --workers N` — concurrent LLM calls. Default: `4`.
* `generate --dry-run` — print queries without storing them.

**Examples**

```bash
# Try it on 10 tools, storing nothing
rsetl synthetic-queries generate --limit 10 --dry-run

# Generate queries for all new or changed tools
rsetl synthetic-queries generate
```

---

### `rsetl search-index`

Build or update the Qdrant vector index used by semantic search. By default, only new or changed text is embedded.

**Options**

* `--recreate` — drop the index and rebuild it, e.g. after changing the embedding model.
* `--dry-run` — report what would change without writing.
* `--limit N` — index only the first N tools.
* `--batch-size N` — batch size. Default: `256`.
* `--model TEXT` — embedding model. Default: `SEARCH_EMBEDDING_MODEL`.
* `--collection TEXT` — Qdrant collection. Default: `tool_search`.
* `--names` — build the experimental index of tool names instead.

**Examples**

```bash
# See what would change
rsetl search-index --dry-run

# Update the index
rsetl search-index
```

---

### `rsetl rollback`

Undo a run's promotion: drop the current tools collection and restore the archive that the run created in its place. See [Tool identity & collection promotion](pipeline.md#tool-identity-collection-promotion).

**Arguments**

* `run_id` — run ID whose archive should be restored.

**Options**

* `--env-file PATH` — file containing environment variables. Default: `.env`.
* `--yes` — skip the confirmation prompt. The current tools collection is dropped without asking.

**Examples**

```bash
# Roll back with a confirmation prompt
rsetl rollback 20260428T090000Z-ab12cd-pre-human-review

# Roll back without prompting
rsetl rollback 20260428T090000Z-ab12cd-pre-human-review --yes
```

---

### `rsetl scheduler`

Run the pipeline on a schedule, or trigger a scheduled job once. See [Unattended scheduling](pipeline.md#unattended-scheduling).

Requires the optional `scheduler` extra: `pip install -e ".[scheduler]"`.

**Options**

* `--env-file PATH` — file containing environment variables. Default: `.env`.

**Subcommands**

* `start` — start the scheduler in the foreground (blocking).
* `run-now <job>` — trigger one job immediately, where `<job>` is `full_pipeline` or `publication_enrichment`.

**Examples**

```bash
# Start the scheduler (runs until interrupted)
rsetl scheduler start

# Trigger the full Phase-A pipeline once, for testing
rsetl scheduler run-now full_pipeline

# Trigger the publication-enrichment job once
rsetl scheduler run-now publication_enrichment
```

Cadences are configured via `FULL_PIPELINE_CRON` and `PUBLICATION_ENRICHMENT_CRON` (see [Environment configuration](#environment-configuration)).

---

### `rsetl runs list`

List available pipeline runs.

Shows a compact summary including run ID, update time, manifest availability, disambiguation output availability, resumability, execution count, and latest executed stages.

**Options**

* `--workdir PATH` — working directory. Default: `.`.
* `--runs-root PATH` — root folder for run outputs. Default: `data/integration/runs`.
* `--json` — output the run list as JSON.

**Examples**

```bash
rsetl runs list

rsetl runs list --json
```

---

### `rsetl runs show`

Show details for a specific run.

By default this prints a human-readable summary with run metadata, latest execution information, paths, and latest options.

**Arguments**

* `run_ref` — run ID or full run directory path.

**Options**

* `--workdir PATH` — working directory. Default: `.`.
* `--runs-root PATH` — root folder for run outputs. Default: `data/integration/runs`.
* `--json` — output the full manifest as JSON.

**Examples**

```bash
rsetl runs show 20260428T090000Z-ab12cd-pre-human-review

rsetl runs show /data/rso/runs/20260428T090000Z-ab12cd-pre-human-review

rsetl runs show 20260428T090000Z-ab12cd-pre-human-review --json
```

---

### `rsetl runs latest`

Show the latest run.

**Options**

* `--workdir PATH` — working directory. Default: `.`.
* `--runs-root PATH` — root folder for run outputs. Default: `data/integration/runs`.
* `--json` — output the full manifest as JSON.

**Examples**

```bash
rsetl runs latest

rsetl runs latest --json
```

---

### `rsetl check-env`

Check environment variables and API connectivity.

**Example**

```bash
rsetl check-env
```

---

## Environment configuration

The pipeline loads environment variables from a `.env` file if present. **[`.env.example`](https://github.com/inab/research-software-etl/blob/main/.env.example) is the canonical, fully-commented list** — copy it and fill in the values:

```bash
cp .env.example .env
```

Only the variables the code actually reads are listed there, with their defaults. The essentials:

```env
# MongoDB (required)
MONGO_HOST=localhost
MONGO_PORT=27018
MONGO_USER=user
MONGO_PWD=pass
MONGO_AUTH_SRC=admin
MONGO_DB=oeb-research-software

# API tokens / keys
OBSERVATORY_ADMIN_TOKEN=...    # required — checked before merge; used by the reindex stage
GITHUB_TOKEN=ghp_...           # disambiguation: issue creation + metadata
GITLAB_TOKEN=...               # disambiguation: metadata
GEPETO_API_KEY=...             # disambiguation: LLM agreement scoring (Gepeto/BSC)
GEPETO_MODEL_A=...             # disambiguation: first opinion model id
GEPETO_MODEL_B=...             # disambiguation: second opinion model id (different family)
HUGGINGFACE_API_KEY=...        # similarity and search-index: embedding model download

# Semantic search (only for `rsetl search-index`)
QDRANT_URL=http://localhost:6333
QDRANT_API_KEY=...

# Scheduling (optional — used only by `rsetl scheduler`, not the VM cron deployment)
FULL_PIPELINE_CRON=0 1 * * mon,thu           # Phase-A cadence (default)
PUBLICATION_ENRICHMENT_CRON=0 3 * * sun       # publication enrichment (default)

# Collection promotion (optional)
TOOLS_ARCHIVE_KEEP=2                          # archives to retain after promotion
```

Collection names have environment overrides (all optional; defaults shown in
parentheses): `MONGO_TOOLS_COLL` (`toolsDev`), `MONGO_TOOLS_STAGING_COLL`
(`toolsDev_next`), `MONGO_TOOLS_ARCHIVE_PREFIX` (`toolsDev_archive_`),
`COMPUTATIONS` (`computationsDev`), `SIMILARITIES` (`similaritiesDev`),
`EMBEDDINGS` (`toolEmbeddingsDev`), `PRETOOLS` (`pretoolsDev`),
`ALAMBIQUE` (`alambiqueDev`), `PUBLICATIONS_COLLECTION`
(`publicationsMetadataDev`), `MONGO_WEBAV_COLL` (`webAvailabilityDev`).

Cross-run state files (`PAIR_DECISIONS_FILE`, `HUMAN_ANNOTATIONS_LOG`,
`GROUP_SPLIT_CORRECTIONS_FILE`) default to paths inside the source tree. In a
container they **must** point at a mounted volume or curator history is lost each
run — see the [Deployment guide](deployment.md).

## Run outputs

Each full pipeline run creates a versioned directory under:

```text
data/integration/runs/<timestamp>-<gitsha>(-tag)/
```

A `latest` symlink points to the most recent run.

Full pipeline runs write a `manifest.json` file containing:

* run ID and run directory;
* git short SHA;
* created and last-updated timestamps;
* paths to generated files;
* latest execution options;
* selected and executed stages;
* masked environment configuration;
* execution history.

Transformation-only runs write their own transformation manifest.

## Help

Use the built-in help commands for contextual usage:

```bash
rsetl --help
rsetl run --help
rsetl run-transformation --help
rsetl enrich-publications --help
rsetl run-webavailability --help
rsetl synthetic-queries --help
rsetl search-index --help
rsetl rollback --help
rsetl scheduler --help
rsetl runs --help
rsetl runs list --help
rsetl runs show --help
rsetl runs latest --help
rsetl check-env --help
```
