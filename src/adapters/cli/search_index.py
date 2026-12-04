"""
Command-line interface for the semantic-search vector index.

    rsetl search-index              # incremental: embed only new/changed text
    rsetl search-index --recreate   # drop and rebuild (e.g. after changing model)
    rsetl search-index --dry-run    # count what would change; write nothing
    rsetl search-index --names      # the experimental names collection instead

Builds the Qdrant collection ``tool_search`` (config ``tool_search_collection``)
from the tools collection and the synthetic queries in ``semantic_search``. See
application/use_cases/semantic_search/search_index.py.

``--names`` builds ``tool_search_exp_names`` (config ``tool_search_names_collection``)
instead: one BM25-only point per tool over its name and labels, with no stopword
removal and no stemming. It loads no embedding model.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from dotenv import load_dotenv

from application.services.stats_generation.similarity.compute_embeddings import (
    load_batch_embedder,
)
from application.use_cases.semantic_search.search_index import (
    build_name_index,
    build_search_index,
)
from infrastructure.config import Credentials, PipelineConfig
from infrastructure.db.qdrant.tool_search_index import (
    NAME_BM25_OPTIONS,
    QdrantToolSearchIndex,
)
from infrastructure.db.repositories import from_config
from infrastructure.logging_config import resolve_level


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rsetl search-index",
        description="Build the tool_search vector index (Qdrant) for semantic search.",
    )
    parser.add_argument("--env-file", "-e", default=".env")
    parser.add_argument(
        "--loglevel", "-l", default=os.getenv("LOG_LEVEL", "INFO"), help="Log level."
    )
    parser.add_argument(
        "--recreate",
        action="store_true",
        help="Drop the collection and rebuild it from scratch.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Index only the first N tools (deletes nothing).",
    )
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument(
        "--model", default=None, help="Dense model (default: SEARCH_EMBEDDING_MODEL)."
    )
    parser.add_argument(
        "--collection",
        default=None,
        help="Qdrant collection (default: tool_search, or tool_search_exp_names "
        "with --names).",
    )
    parser.add_argument(
        "--names",
        action="store_true",
        help="Build the experimental BM25-only names collection (name + labels).",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Report what would change only."
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    load_dotenv(args.env_file, override=True)
    logging.basicConfig(level=resolve_level(args.loglevel))

    credentials = Credentials.from_env()
    if args.names:
        config = PipelineConfig.from_env(tool_search_names_collection=args.collection)
        summary = build_name_index(
            from_config(config),
            QdrantToolSearchIndex(
                config.qdrant_url,
                config.tool_search_names_collection,
                api_key=credentials.qdrant_api_key,
                bm25_options=NAME_BM25_OPTIONS,
            ),
            recreate=args.recreate,
            limit=args.limit,
            batch_size=args.batch_size,
            dry_run=args.dry_run,
        )
        print(f"Done. {summary.line()}")
        return 0

    config = PipelineConfig.from_env(
        search_embedding_model=args.model, tool_search_collection=args.collection
    )
    repos = from_config(config)
    index = QdrantToolSearchIndex(
        config.qdrant_url,
        config.tool_search_collection,
        api_key=credentials.qdrant_api_key,
    )
    embedder = load_batch_embedder(
        config.search_embedding_model,
        hf_token=credentials.huggingface_api_key,
        batch_size=64,
    )
    summary = build_search_index(
        repos,
        index,
        embedder,
        recreate=args.recreate,
        limit=args.limit,
        batch_size=args.batch_size,
        dry_run=args.dry_run,
    )
    print(f"Done. {summary.line()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
