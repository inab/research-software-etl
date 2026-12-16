# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Project Does

ETL pipeline that consolidates, deduplicates, and enriches metadata for research software in the life sciences. It pulls records from multiple registries (ToolShed, Bioconductor, Galaxy, BioTools, etc.), normalizes them, detects and resolves conflicts, calculates FAIRness scores, and stores the result in MongoDB.

## Commands

**Installation:**
```bash
pip install -e .           # standard install
pip install -e ".[dev]"    # with dev dependencies (black, ruff, mypy, pytest)
pip install -e ".[docs]"   # with mkdocs dependencies
```

**Run the pipeline:**
```bash
rsetl run                                  # full integration pipeline
rsetl run --from-stage <stage>             # start from a specific stage
rsetl run --until <stage>                  # run up to and including a stage
rsetl run --only <stage>                   # run exactly one stage
rsetl run --resume-run <run_id_or_path>    # resume a previous run
rsetl run --tag <label>                    # tag this run for identification
rsetl run --dry-run-disambiguation         # disambiguation without creating GitHub issues (testing only)
rsetl run --no-issues                      # LLM disambiguation; disagreements stay pending, no issues opened
rsetl check-env                            # validate env vars and API connectivity
rsetl runs list / show <id> / latest       # inspect past runs
```

**Tests:**
```bash
pytest                   # all tests (excludes @manual)
pytest -m manual         # only manual tests (require full env setup)
pytest tests/path/file.py::TestClass::test_name   # single test
pytest --cov             # with coverage
```

**Linting / formatting:**
```bash
black src/ tests/        # format
ruff check src/ tests/   # lint
mypy src/                # type check
```

**Docs:**
```bash
mkdocs serve             # local preview at http://127.0.0.1:8000
mkdocs build             # static build
```

## Architecture

Clean architecture with four layers: `adapters` → `application` → `domain` → `infrastructure`.

```
src/
├── adapters/cli/          # CLI entry points (Typer); one subcommand per major stage group
├── application/
│   ├── use_cases/         # Orchestrates sequences of services for each pipeline stage
│   └── services/          # Domain logic: grouping, conflict detection, disambiguation, FAIR scoring
├── domain/models/         # Pydantic models: PretoolsEntryModel, ToolEntryModel, PublicationEntryModel
└── infrastructure/
    ├── db/mongo/          # MongoDB adapter + repositories (raw, standardized, publications)
    ├── storage/           # JSONL/JSON file I/O for inter-stage data
    └── external/          # API clients (Europe PMC, Semantic Scholar, Gepeto)
```

**Pipeline stages (in order):**

1. **Transformation** — fetch raw entries from MongoDB source collections, standardize to `PretoolsEntryModel`, write to `pretools` collection
2. **Grouping & recovery** — cluster related records by repo URL and name; recover entries shared across groups
3. **Remove OEB metrics** (optional) — drop low-information OpenEBench metrics
4. **Conflict detection** — find duplicates/inconsistencies within groups
5. **Simplification** — reduce block complexity
6. **JSON→JSONL conversion** — prepare for downstream processing
7. **Disambiguation** — resolve conflicts via heuristics and LLM-assisted scoring; ambiguous cases create GitHub issues for curators
8. **Human updates** (optional) — apply curator decisions stored as Git annotations
9. **Merge** — produce the final tool entries, carrying each one's `_id` over from the run before, into the *staging* collection `tools_staging` (see *Tool identity* below). In `rsetl run` merge only builds; `promote` swaps it in
10. **License normalization** — map license strings to SPDX identifiers, in the staging collection (`--staging`)
11. **Reindex** — ask the observatory API to build the search/filter indexes on the staging collection (see *Tool indexes* below)
12. **Promote** — archive the live `tools` collection and rename staging into its place (`finalize_run`). Merge, reindex and promote are coupled in `_resolve_selected_stages`: `--no-merge` skips all three
13. **FAIRsoft scores** — calculate FAIR compliance metrics per tool (via the `fairsoft-core` engine). Incremental by default: `fair_scores` only scores tools whose `last_updated_at` falls within `--updated-within-days` (default 30), mirroring the transformation stage. `--updated-within-days 0` scores every tool. This works because merge only bumps a tool's `last_updated_at` when its content actually changed (see *Tool identity*)
14. **Statistics** — aggregate metrics for visualization
15. **Similarity** — precompute nearest neighbours per tool

**Run management:** Each execution creates a timestamped directory under `data/integration/runs/<YYYYMMDDTHHMMSSZ-<git_sha>[-tag]>/` with a `manifest.json` tracking stage inputs, outputs, and completion state. `--resume-run` uses this manifest to skip completed stages. `data/integration/runs/latest` symlinks to the most recent run.

**Key patterns:**
- `DatabaseAdapter` is a Protocol; all database access goes through typed repositories rather than raw pymongo calls
- Each entry has a `@metadata` dict (provenance, source) alongside its `data` payload
- Large collections are processed in batches via generators to avoid loading everything into memory
- All credentials and API tokens come from `.env` (MongoDB URI, GitHub, GitLab, Gepeto, HuggingFace)
- Tests use `.env` auto-loading; tests requiring a live environment are marked `@pytest.mark.manual`

**Configuration (`src/infrastructure/config.py`):**

Collection names and file paths live in `PipelineConfig`; API tokens live in `Credentials`; CI provenance lives in `CIContext`. Nothing below `adapters/` reads the environment.

Each stage CLI builds the config once, from env vars plus its own argv, and passes it down:

```python
config = PipelineConfig.from_env(grouped_json_path=args.grouped_entries_file)
grouping_and_recovery_process(config)
```

`run_full` executes each stage as a *subprocess*, so config is constructed once per stage process, not once per pipeline. Env vars and CLI flags are how the orchestrator talks to stages.

- Adding a path or collection name? Add a field to `PipelineConfig` — do not inline a literal.
- `Credentials` is kept separate from `PipelineConfig` so tokens can't ride along into logs or the run manifest; its `__repr__` is redacted.

**Database access (`src/infrastructure/db/`):**

Application code never names a collection or calls a Mongo verb. It receives a `Repositories` bundle — the database's counterpart to `ExternalClients` — and asks a repository for what it wants:

```python
config = PipelineConfig.from_env(...)
repos = Repositories.from_config(config)   # built once, at the CLI
grouping_and_recovery_process(config, repos)
```

`Repositories.from_config` wires every repository (`alambique`, `pretools`, `tools`, `tools_staging`, `publications`, `license_mapping`, `computations`, `similarities`, `web_availability`) over one adapter. Building it is free: `MongoDBAdapter` keeps its pymongo client in a *class* attribute and connects on first use, so each stage subprocess wires its own without multiplying connections.

Use cases take the whole `Repositories` bundle; services take the one narrow repository they need (`count_types_tools(tools, tag, computations)`), so a service's signature says exactly which collections it can touch.

- Need a new query? Add a method to the repository, not a `fetch_entry` call in `application/`.
- Need a new collection? Add a field to `PipelineConfig` and a slot to `Repositories`.
- Driver types stay in `infrastructure/`. `WebAvailabilityRepository` builds its own `pymongo.UpdateOne`s; callers pass plain dicts. `tests/test_architecture.py` fails the build if `pymongo` is imported anywhere under `application/`.
- `DatabaseAdapter` (`infrastructure/db/database_adapter.py`) is satisfied *structurally* — concrete adapters must not inherit from it. It used to be inherited, and because its method bodies are `pass`, a method the adapter didn't implement returned `None` instead of raising.

**Tool identity (`src/application/services/integration/tool_identity.py`):**

A tool's `_id` must outlive the run that produced it: FAIR scores upsert on `computationsDev.createdFrom = [str(tool._id)]`, and the front-end looks tools up by `similaritiesDev.tool_id`. Merge used to insert documents with no `_id`, so MongoDB minted a new one every run and every one of those references went stale.

A tool's lineage is its `source` list — the pretools entries it was merged from. Each newly merged tool inherits the `_id` of the previous tool it shares the most lineage with. Ordering (`previous.created_at ASC, previous._id ASC, overlap DESC, block_key ASC`) makes two rules fall out: when several tools collapse into one, the **oldest** id survives; when one tool splits, the **dominant** successor keeps it. `assign_identities` is pure and total — no database, no dependence on iteration order.

A tool document carries two timestamps named to match pretools: `created_at` (set once, when the tool first appears, and carried forward by every successor) and `last_updated_at` (the last merge that changed its content — see *Content fingerprint* below). These replaced the earlier `first_seen` / `timestamp` fields; `previous_tool_from_document` still reads the old names so a collection written before the rename carries its dates across the first post-rename run. The tool `source` field is lineage (a list of pretools ids), unrelated to pretools' own `source`.

Merge therefore cannot write into the live collection: it is what the new entries inherit from. It builds into `tools_staging` (`toolsDev_next`), then `finalize_run` archives the live collection as `toolsDev_archive_<run_id>` and promotes staging in its place — two atomic renames. `rsetl rollback <run_id>` reverses it. The merge CLI on its own builds and promotes; `--no-promote` builds only. `rsetl run` always passes `--no-promote` and runs `finalize_run` as its own `promote` stage, after license normalization and reindex have finished staging.

The merge stage prints `preserved / new / retired / contested`. **`contested` is the number to watch**: it counts tools where the oldest ancestor won over one that shared more lineage. If it is not near zero on a real run, the ordering above deserves a second look.

**Content fingerprint (change detection).** A tool's update time used to be set to `now()` on every merge, so it was a "this run touched it" marker, not a "content changed" one — which made the FAIR stage (keyed on it) recompute every tool every run. Merge now stores a `content_hash` on each tool (`content_hash` in `tool_identity.py`: an order-insensitive fingerprint of `data`, because the merge validators call `list(set(...))` and list order is not stable run to run). When a merged tool's hash matches the ancestor it continues, it **keeps the ancestor's `last_updated_at`**; only genuinely changed tools get a fresh one. That is what makes incremental FAIR (above) correct. Caveat: the hash covers a tool's own `data` (including its publication id list), not the contents of the linked publication documents — a publication whose metadata changes without any change to the tool will not bump the tool's `last_updated_at`.

**Source → model mapping.** `docs/metadata-mapping.md` documents, per source, which raw field becomes which model field and why some are deliberately left out (ToolShed `homepage`/`repository` are wrapper repos and would merge unrelated tools in grouping; Bioconda `extra.recipe-maintainers` are packagers, not authors). Keep it in step with the transformers. Two rules from it: validation drops only the invalid value — a list item, or a key inside an item — not the whole field (`shared.utils.validate_and_filter`; a field is dropped whole only when the field itself has the wrong shape); and publication titles go through `clean_title` (BibTeX braces, LaTeX accents, whitespace) before they are stored or matched, because publications without a DOI are matched by exact title. An existing publication is reused unchanged, so a standardizer fix only reaches publications inserted after it — stored ones need a backfill (`scripts/database/clean_publication_titles.py` is the model). A transformer change only reaches raw records re-transformed after it: run transformation once with `--updated-within-days 0`.

**Tool indexes (the `reindex` stage).** Merge builds staging by plain inserts, so it has only its `_id` index; promoted like that, it breaks the API's `/search` (`text index required for $text query`) and turns filtered searches into collection scans. `renameCollection` *keeps* indexes, so `rsetl run` indexes staging **before** promoting it: `merge → license-normalization → reindex → promote`, and the live collection is never unindexed (only the millisecond gap between `finalize_run`'s two renames remains). The index *definitions* live in the API repo (they encode its query shapes and a collation that must match the search route), so the pipeline does not own them: the `reindex` stage (`adapters/cli/integration/reindex.py`) POSTs to the API's admin reindex endpoint via `ObservatoryApiClient` with `collection: <tools_staging_collection>`, and the API builds them. The API accepts only `<TOOLS>` and `<TOOLS>_next` (400) for a collection that exists (404), so the staging name must stay the API's `TOOLS` + `_next`.

- *Staging mode* (`--staging`; `_targets_staging` — whenever the invocation includes merge or promote, so also a resume between them): any failure exits 1, which stops the run **before** promote and leaves the live collection as it was. The stage also checks the response's `tools.collection` is the staging name, because an API predating the `collection` field ignores it and indexes the live collection with a 200.
- *Live mode* (`rsetl run --only reindex`): repair for a collection promoted without indexes; an API failure only warns and exits 0.
- A missing `OBSERVATORY_ADMIN_TOKEN` is checked *before* merge runs (in `run_full`). Rollback needs no reindex — it restores the archive, indexes and all.

**Synthetic queries (semantic search) — not yet a pipeline stage.**

Semantic search does dense retrieval over LLM-written *synthetic queries* per tool, stored one document per tool in `semantic_search` (`{tool_id, status, queries, input_hash, prompt_version, model, generated_at}`). The prompt, the context built from a tool, and the parsing/filtering of answers live in one place, `application/services/semantic_search/synthetic_queries.py`; both ways of running the LLM go through it:

- `rsetl synthetic-queries export` → batch job on MareNostrum 5 (`hpc/mn5/`, see its README) → `rsetl synthetic-queries import`. MN5 compute nodes cannot reach MongoDB, hence the JSONL hand-off; `hpc/mn5/generate_queries.py` is a generic, resumable vLLM batch runner (one engine per job, decoding constrained to the exported JSON schema, sharded output, a provenance manifest) that imports nothing from the pipeline — deep validation stays in the pipeline, at import.
- `rsetl synthetic-queries generate` — online, one Gepeto call per tool (`GEPETO_QUERY_MODEL`).

Incremental rules: a tool is (re)generated only when it has no document, or its `input_hash` (sha256 of the exact context the LLM sees — *not* `content_hash`, which churns with versions and download URLs) or `PROMPT_VERSION` changed; `--force` regenerates regardless (e.g. after switching model — the model is recorded but not part of the fingerprint). Tools with no description, help text, topics or operations are stored as `insufficient` without an LLM call, and so is any tool the LLM returns no usable queries for; failures are not stored, so they are retried. Whole-collection runs delete documents of retired tools. `import` skips results whose tool changed since the export (`stale`). Context building sorts every list it reads, because merge's list order is not stable run to run and must not change `input_hash`. When this becomes a stage, it is `export` (after `reindex`), the MN5 job, and `import`.

Prompt version 2 (`README_PROMPT_VERSION`) adds the tool's GitHub README to the context, and is the CLI's default (`--prompt-version 1` for the record alone; the v1 prompt must stay byte-identical, or every stored v1 document regenerates). The use cases take a `ReadmeSource`; the CLI passes `ReadmeCache` (`infrastructure/storage/readme_cache.py`, file `readme_cache_path`), one row per repo, fetching misses through `GitHubClient` (~7s each). A cached README is never refetched — that keeps `input_hash` stable — and repos without one are cached as null (`--refetch-missing-readmes` retries them). `import` reads the cache without fetching, to recompute the v2 `input_hash`; import against the cache the export used.
- *Fetching* — `GitHubClient.get_readme_via_metadata`, entirely through the github-metadata-api. `/metadata/user` lists the repo's documentation and `/metadata/content/user` reads the root README. The API only classifies Markdown READMEs as `readme`, so it falls back to `README.rst`, `README` and `README.txt`.
- *Which tools* — `readme_repos`: use a README only when the tool has exactly one GitHub repo and no other tool shares it (computed over the whole collection, whatever the tag scope). A hub repo's README describes the hub, not the tool (`ucscgenomebrowser/kent` backs 171 tools). About 8.7k of the 10.3k tools with a GitHub repo qualify.
- *Cleaning* — `clean_readme` drops code blocks, badges, images, HTML, RST markup and link targets. It also drops whole sections under boilerplate headings (installation, licence, citation, tests, development, benchmarks, documentation, …; `_BOILERPLATE_HEADING`) and caps the excerpt at `MAX_README_CHARS`. The excerpt goes last in the context, under `README (excerpt):`, so it is part of `input_hash`.
- *Prompt* — v2 adds two rules. It tells the model to use the README for specifics but to ignore boilerplate, example datasets, benchmark figures, version numbers and implementation internals. It also asks for queries of "mostly 4-10" words: the README made them long, with 13% at 12+ words before this rule and 4% after.

**Vector index (`rsetl search-index`).** Builds the Qdrant collection `tool_search` (`QDRANT_URL`, `QDRANT_API_KEY`) from `tools` + `semantic_search`. One `description` point per tool (dense over name + longest description + topics/operations/input/output terms (topics are not EDAM-only: they include `biocViews` and GitHub topics); BM25 sparse over every name and description, computed **server-side** by Qdrant's `qdrant/bm25`, so searchers send text, not tokens) and one dense `synthetic_query` point per stored query. Payload: `tool_id`, `kind`, `name`, `type`, `sources`, `text`, plus `prompt_version`/`model` on queries; keyword indexes on `tool_id` (group-by), `kind`, `type`, `sources`, `prompt_version`. Point ids are uuid5 of tool id + role (query text, not position), and `text_hash`/`payload_hash` make reruns incremental: re-embed changed text, overwrite changed payloads, delete retired points. Dense model `SEARCH_EMBEDDING_MODEL` (gte-modernbert-base, as similarity); changing it needs `--recreate`.

*Experimental names collection* (`rsetl search-index --names` → `tool_search_exp_names`, config `tool_search_names_collection`, env `QDRANT_TOOL_SEARCH_NAMES_COLL`): one sparse-only `name` point per tool, BM25 over `data.name` + `data.label` (deduplicated case-insensitively), no dense vector, no embedder loaded. Its BM25 runs with `NAME_BM25_OPTIONS` (`infrastructure/db/qdrant/tool_search_index.py`): no stopwords, no stemming, lowercased, `avg_len=3`. Searchers must send query `Document`s with the same options. Changing the options does not change `text_hash`, so it needs `--names --recreate`.

**Search evaluation lives in a separate repo, `search-eval`** (sibling checkout `../search-eval`): the README prompt experiment, the query/record similarity and query-diversity analyses, their data and results. It imports this package rather than copying it — `parse_queries`, `build_request`, `clean_readme`, `vocabulary`, the clients — so renaming or changing the signature of anything in `synthetic_queries.py` can break it. The split rule: what a stage or `rsetl` command runs stays here; what samples, compares, scores or plots goes there.

Queries naming the tool are dropped (`_mentions`), except for names made only of *vocabulary*: words found in the descriptions of at least `MIN_VOCABULARY_DF` (50) tools, computed over every tool on each run (`vocabulary`). Without that exemption a tool called `driver` lost every "cancer driver genes" query. The trade-off is that very widely cited names (`samtools`, `blast`) may appear in their own queries.

**External API clients (`src/infrastructure/external/`):**

**Every HTTP call the pipeline makes lives here**, behind a client class — not just the tokened ones. `ExternalClients.from_credentials(creds)` bundles them, and the CLI threads that bundle down the disambiguation chain (`run_full_disambiguation → disambiguate_blocks → process_conflict → {proxy, conflict_builder → enrich_links}`).

- Tokened, each holding its token as a constructor argument: `GepetoClient` (BSC LLM provider, both disambiguation opinions and online synthetic queries; `query` returns the response's `usage` plus `latency_s`, `total_s`, `attempts`, `http_status` and, on failure, `error`, and has a constructor `timeout`, `DEFAULT_TIMEOUT` = 300 s per attempt — `None` waits forever, which is how one stalled request once held a disambiguation run for 17 hours), `GitHubClient`, `GitLabClient`. (`HUGGINGFACE_API_KEY` still exists as a *credential* — it authenticates embedding-model downloads in the similarity stage — but there is no `HuggingFaceClient`; embeddings go through `sentence-transformers`, not this bundle.)
- Tokenless, bundled for the same reason — a service that owns a `requests.Session` cannot be run offline: `UrlChecker`, `PyPIClient`, `SourceForgeClient` (Cloudflare retry/backoff), `BitbucketClient`, `HeadlessBrowserFetcher` (Playwright).
- Built directly by the CLI that needs them, not bundled: `EuropePmcClient`, `SemanticScholarClient`, `CrossrefClient` (its `mailto` is a CLI flag, not a credential), and `ObservatoryApiClient` (tokened with `OBSERVATORY_ADMIN_TOKEN`, used only by the `reindex` stage — see *Tool indexes* above).

`UrlChecker` is the "is this URL reachable, and where does it end up?" seam: `probe()` (HEAD, falling back to GET) for the web-availability stage, `resolve_redirects()` for GitHub redirect resolution in conflict detection and for link enrichment. Those three each owned a `requests.Session` before, so none of them could run without a network.

No module under `application/` may read a token, build an `Authorization` header, or make an HTTP request. Services receive `clients` (or the one narrow client they need — `run_update_web_availability_daily(cfg, repos, url_checker)`) and call methods on it. `tests/test_architecture.py` fails the build if `requests`, `httpx`, `playwright` or `urllib.request` is imported under `application/` or `domain/`.

Tests inject fakes into `ExternalClients` rather than patching module globals — see `tests/application/services/integration/test_agreement_proxy.py`. `fake_clients()` leaves the three tokened slots `None` (so an unexpected reach-through raises) but fills the tokenless fetchers with offline fakes, so no test can reach the network by forgetting one. That is not hypothetical: while the disambiguation tests patched `enrich_links.get_link_content`, the redirect check underneath it went unpatched and hit the live network on every conflict.

**Tests:**

`pytest` runs green offline: no MongoDB, no API keys, no network. Two rules keep it that way.

1. **Inject fakes; don't patch.** `tests/fakes.py` has `FakeDatabaseAdapter` (in-memory, implements the `DatabaseAdapter` protocol), `fake_repos()`, `FakeGitHubClient` and `fake_clients()`. Build a `Repositories`/`ExternalClients` out of fakes and pass it in. `fake_repos()` wires only the collections you ask for, so a use case reaching for one you didn't wire raises instead of appearing to work.
2. **Patch targets must not be prefixed with `src.`** The package installs as `application.*`, so `monkeypatch.setattr("src.application...")` patches a *different module object* and silently patches nothing — the real function then runs against the real API or database. Several tests carried this bug: they were hitting live LLM endpoints and would have opened real GitHub issues.
3. **`@pytest.mark.manual` is a last resort**, for what genuinely cannot be faked (excluded by `addopts = -m "not manual"`; run them with `pytest -m manual`). It is not free: while the disambiguation tests were manual, nobody ran them, and they silently rotted — their expected values had drifted from the code in two places. If you mark a test manual, you are choosing not to run it.

Test modules are packages (`tests/**/__init__.py`): two `test_disambiguation.py` files exist in different directories, and without `__init__.py` pytest imports both by bare basename and they collide. `pytest.ini` sets `testpaths = tests` so the vendored legacy `FAIRsoft/` tree is not collected.

`tests/test_architecture.py` enforces the two layering rules below — it will fail the build, so read it before working around it.

**Deployment (Docker / the VM):**

The pipeline runs on a VM as a container built from `Dockerfile` and published by CI (`.github/workflows/build_image.yml`) to `ghcr.io/inab/research-software-etl` on `v*` tags/releases — the same pattern as the importers (`ghcr.io/inab/*-importer`). `docker-compose.vm.yml` defines two one-shot services off that one image: `rsetl-full` (`command: ["run"]`, twice weekly) and `rsetl-webavailability` (`command: ["run-webavailability"]`, daily). Both are `restart: "no"` and triggered by host cron (`docker compose ... run --rm <svc>`, stdout redirected to `logs/`); credentials come from `.env` via `env_file` (documented in `.env.example` — never bake it into the image, `.dockerignore` excludes it).

Non-obvious constraints the image shape depends on — don't undo them:
- `run_full` spawns each stage as `python -m src.adapters.cli...` from the working directory, so the image **must** keep the whole `src/` tree at `WORKDIR=/app` *and* `pip install -e .` (editable), so `rsetl` and the `adapters.*` those stages import both resolve to the same files. A non-editable install would leave `python -m src.adapters...` importing a second copy from cwd.
- CPU-only torch is installed explicitly (`--index-url .../whl/cpu`) before the package, so `sentence-transformers` doesn't drag in the multi-GB CUDA build. The similarity stage now auto-selects the device (`compute_embeddings._select_device`: CUDA → MPS → CPU) — it used to hardcode `device="mps"`, which only exists on Apple Silicon and crashed in the Linux container.
- `HeadlessBrowserFetcher` launches `channel="chrome"`, so the image runs `playwright install --with-deps chrome` (real Google Chrome + its OS libs), and the launch args carry `--no-sandbox --disable-dev-shm-usage` because Chrome's setuid sandbox can't run as root in a container.
- `data/` is a mounted volume; run outputs land there. **The cross-run state files default to paths inside `src/`** (`PAIR_DECISIONS_FILE`, `HUMAN_ANNOTATIONS_LOG` — see the debt note about `pair_decisions_path` below), which in a `--rm` container is the ephemeral layer. `docker-compose.vm.yml` redirects them onto the `data/` volume via env vars so curator history survives; seed `data/integration/pair_decisions.jsonl` from the committed file on first deploy.
- Without `.git` in the build context the run id's git-sha falls back to `nogit` (`_git_short_sha`) — expected for the container.

**Known architectural debt — do not make it worse:**
- There is no mongo singleton any more: `mongo_db_singleton.py` is deleted, and every stage — the core pipeline, `stats_generation` and `web_availability` alike — takes a `Repositories` argument. Do not build a `MongoDBAdapter()` below `adapters/` to get around it; `tests/test_architecture.py` fails the build if you do. (The one-off scripts under `scripts/` construct their own adapter, and are outside these rules.)
- Do not add new `os.getenv` calls below `adapters/` — read config once at the CLI layer via `PipelineConfig.from_env()` and pass it down.
- `build_disambiguated_record`'s zero-pair branch and `build_no_conflict_record` describe the same situation differently — one labels it `no_conflict` without the "different names" caution, the other `merged` with it. Harmless downstream (`merge_entries` treats both labels alike), but they should agree.
- A stage must not write into the working tree. The disambiguation chain (`run_full_disambiguation → disambiguate_blocks → process_conflict → run_second_round`) takes the `PipelineConfig` the CLI built and gets **every** path from it — inputs, the disambiguated-blocks output, the pair-decision cache, and the proxy diagnostics, which `run_full` points at `data/integration/runs/<run_id>/results_proxy.<run_id>.jsonl` (each model's payload there carries a `meta` dict: that call's `usage`, `latency_s`, `total_s`, `attempts`). It used to construct a `PipelineConfig()` *inline*, whose defaults are relative to the repository root, so a run appended to tracked files instead (`scripts/data/results_proxy.jsonl` is 10k lines of committed residue from exactly that). Do not reintroduce an inline `PipelineConfig()` in a service that writes.
  - The stage's log goes to `disambiguation.<run_id>.log` in the run directory (`--log-file`), with a line before every link enrichment and Gepeto request, so whatever hangs is the last line.
  - Two read-only fallbacks remain and are harmless: the GitHub issue *template* in `issues.py` and the repository blacklist in `group_entries.py`, both checked-in inputs.
  - `pair_decisions_path` is deliberately **not** run-scoped: it is the curator decision history and accumulates across runs.
