"""
Promote stage: swap the staging tools collection into place.

`rsetl run` splits what the merge CLI does alone (build, then promote) so the
staging collection can be finished first: merge builds it, license
normalization rewrites it, reindex has the API build its indexes, and only then
does this stage rename it over the live one. renameCollection keeps indexes, so
`/search` never sees an unindexed collection.

The live collection is archived as `<archive_prefix><run_id>`;
`rsetl rollback <run_id>` puts it back.
"""

import argparse
import logging

from dotenv import load_dotenv

logger = logging.getLogger("rs-etl-pipeline")


def main():
    parser = argparse.ArgumentParser(
        description="Archive the live tools collection and promote the staging one."
    )
    parser.add_argument(
        "--run-id",
        help=(
            "Identifier of this run. Names the archive the live tools collection is "
            "moved to, so `rsetl rollback <run-id>` can undo it."
        ),
        type=str,
        dest="run_id",
        required=True,
    )
    parser.add_argument(
        "--env-file",
        "-e",
        help="File containing environment variables to be set before running.",
        default=".env",
    )
    args = parser.parse_args()

    load_dotenv(args.env_file)

    from application.use_cases.integration.finalize_run import finalize_run
    from infrastructure.config import PipelineConfig
    from infrastructure.db.repositories import from_config

    config = PipelineConfig.from_env()
    repos = from_config(config)

    result = finalize_run(args.run_id, config, repos)
    print(f"Promoted {config.tools_staging_collection} -> {result['promoted']}")
    if result["archived_as"]:
        print(f"Previous collection archived as {result['archived_as']}")
        print(f"To undo: rsetl rollback {args.run_id}")
    if result.get("pruned"):
        print(
            f"Dropped {len(result['pruned'])} stale archive(s): {', '.join(result['pruned'])}"
        )


if __name__ == "__main__":
    main()
