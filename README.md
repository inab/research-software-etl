
# Research Software Observatory – Data Pipeline 
Metadata integration and quality assessment of research software.

## Overview  

This repository contains the data pipeline that powers the Research Software Observatory—a platform for monitoring and assessing the quality and FAIRness of research software in the life sciences.

It consolidates software records, resolves duplicates, and precomputes the quality and FAIRness statistics displayed in the Observatory’s interface. 

-> 📄 [Documentation](https://inab.github.io/research-software-etl/)

## Pipeline 

The ETL runs in modular stages, which can be executed independently or orchestrated end-to-end through the unified CLI command rsetl. 

1. Transformation – Fetches raw records from source collections and standardizes them.
2. Blocking and recovery – Groups related software records from normalized data.
3. Metrics removal (optional) – Filters low-information OpenEBench metrics.
4. Conflict detection – Identifies inconsistent or duplicate records.
5. Simplification – Reduces block complexity for later processing.
6. Conversion to JSONL – Formats data for large-scale or LLM-based steps.
7. Disambiguation – Uses heuristics and AI-assisted agreement scoring to resolve conflicts.
8. Human integration (optional) – Incorporates curator decisions from Git-based annotations.
9. Merge – Produces final, merged software entries in a staging collection.
10. License normalization – Maps license strings to SPDX identifiers.
11. Reindex – Builds the search and filter indexes on the staging collection.
12. Promote – Archives the live collection and puts the staging one in its place.
13. FAIRsoft scores – Computes FAIR compliance metrics per tool.
14. Statistics – Aggregates metrics for visualization and longitudinal monitoring.
15. Similarity – Embeds tool descriptions and precomputes the top-10 nearest neighbours per tool to power "similar software" recommendations.

Each execution creates a versioned run directory under `data/integration/runs/<run_id>/` with a manifest file tracking inputs, outputs, and environment metadata.

## Getting started 

```
# install in editable mode
pip install -e .

# set up environment variables (MongoDB + API tokens)
cp .env.example .env        # then fill in the values
# .env is auto-loaded; every variable the pipeline reads is documented there

# run full integration
rsetl run
``` 

All intermediate and final files are automatically stored in timestamped directories, and a latest symlink always points to the most recent run.

## Semantic search

Two commands prepare the data behind semantic search. They are run separately, after the pipeline, and are not part of `rsetl run`.

1. **Synthetic queries**: an LLM writes example search queries for each tool from its metadata and GitHub README. They are stored in MongoDB.
2. **Vector index**: tool descriptions and synthetic queries are indexed in [Qdrant](https://qdrant.tech/) for hybrid search (dense embeddings + BM25).

```
# 1. generate queries through Gepeto
rsetl synthetic-queries generate

# 2. build or update the vector index
rsetl search-index
```

Both steps are incremental: only new or changed tools are processed. Set `QDRANT_URL` and `QDRANT_API_KEY` for the index, `GITHUB_TOKEN` to fetch READMEs, and `GEPETO_API_KEY` to generate queries.

See [search-eval](https://github.com/EvaMart/search-eval) for an explanation and evaluation of the semantic search.

## Deployment

The pipeline ships as a Docker image published to GitHub Container Registry. CI (`.github/workflows/build_image.yml`) builds and pushes `ghcr.io/inab/research-software-etl` on `v*` tags and published releases (and `:latest` on manual runs of the default branch), mirroring how the importers (`ghcr.io/inab/*-importer`) are deployed.

On the VM, `docker-compose.vm.yml` defines two one-shot services off that single image, each triggered by host cron:

```
# full integration pipeline (twice weekly)
docker compose -f docker-compose.vm.yml run --rm rsetl-full

# web-availability refresh (daily)
docker compose -f docker-compose.vm.yml run --rm rsetl-webavailability
```

Both services read credentials and collection overrides from `.env` (`env_file`); the image never bakes it in. `data/` is mounted so run outputs and the cross-run curator history survive `--rm` containers. See `.env.example` for the full list of variables and `Dockerfile` for the image build.


## Repository structure 

Clean architecture with four layers (`adapters → application → domain → infrastructure`):

```
src/adapters/                # CLI entry points (rsetl) and the scheduler
src/application/             # Use cases (workflows) and services (domain logic + I/O)
src/domain/                  # Pydantic models and repository protocols
src/infrastructure/          # MongoDB adapter/repositories, API clients, config
scripts/                     # One-off utilities (outside the architecture rules)
data/integration/runs/       # Versioned outputs per run (git-ignored)
```

See the [Development Guide](https://inab.github.io/research-software-etl/development/) for details.


