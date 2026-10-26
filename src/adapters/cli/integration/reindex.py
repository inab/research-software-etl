"""
Reindex stage: have the API build the tools indexes, before promotion if we can.

Merge builds a fresh tools collection that carries nothing but its default `_id`
index; without the API's `/search` text index and filter indexes, `/search` fails
and filtered searches scan the collection. This stage asks the API to build them
(the index definitions live in the API repo; the pipeline only triggers them).

Two modes:

- `--staging` (what `rsetl run` uses): index the staging collection merge just
  built, *before* the `promote` stage renames it into place. renameCollection
  keeps indexes, so the live collection is never without them. Any failure here
  exits non-zero: nothing has been promoted yet, so failing the run leaves the
  live collection as it was, indexed and serving.
- default: index the live collection. For a collection that was promoted
  without indexes (e.g. by the merge CLI on its own). An API failure then only
  warns and exits 0 -- the collection is already live, and the API re-ensures
  indexes on its next restart anyway.

A missing token is a misconfiguration and exits non-zero in both modes -- the
orchestrator also checks it up front, before merge runs.
"""

import argparse
import logging
import sys
from dotenv import load_dotenv

logger = logging.getLogger("rs-etl-pipeline")


class ReindexError(RuntimeError):
    pass


def check_report(report: dict, expected_collection: str) -> None:
    """
    Raise unless the API says it indexed ``expected_collection``.

    An API predating the ``collection`` field ignores it and indexes its live
    collection instead -- a 200 that would leave staging unindexed. So would an
    API configured with a different tools collection or database than the
    pipeline. The response names the collection it indexed; trust that, not
    the status code.
    """
    tools = report.get("tools") or {}
    indexed = tools.get("collection")
    if indexed != expected_collection:
        raise ReindexError(
            f"the API indexed {indexed!r}, not {expected_collection!r}: it predates "
            "the `collection` field, or its TOOLS setting does not match the "
            "pipeline's tools collection"
        )
    if not any(name != "_id_" for name in tools.get("indexes", [])):
        raise ReindexError(f"the API reports no indexes on {indexed!r} beyond _id")


def reindex(config, client, staging: bool = False, force_text: bool = False) -> int:
    """Run the stage; return the process exit code."""
    collection = config.tools_staging_collection if staging else config.tools_collection
    try:
        report = client.ensure_tools_indexes(
            force_text=force_text, collection=collection if staging else None
        )
        check_report(report, collection)
    except Exception as exc:
        if staging:
            # Nothing is promoted yet. Failing here stops the run before the
            # promote stage, so the live collection stays as it was.
            logger.error(
                "Reindex of staging collection '%s' failed: %s", collection, exc
            )
            print(
                f"❌ Reindex of '{collection}' failed: {exc}\n"
                f"   Not promoting: '{config.tools_collection}' is unchanged. Fix the "
                "API call, then resume the run from the reindex stage."
            )
            return 1
        # The collection is already live; do not fail the run. The next API
        # restart also re-ensures indexes, so this closes the window rather than
        # being the only path.
        logger.error(
            "Reindex call failed: %s. The live tools collection may have only its "
            "_id index -- /search will fail until indexes are rebuilt. Restart the "
            "API or run its scripts/create_indexes.py.",
            exc,
        )
        print(
            "⚠️  Reindex failed -- tools are live but /search indexes may be "
            "missing. Restart the API or run scripts/create_indexes.py."
        )
        return 0

    print(f"Built indexes on '{collection}' via {config.observatory_api_url}")
    logger.info("Reindex response: %s", report)
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="Have the observatory API build the tools indexes."
    )
    parser.add_argument(
        "--staging",
        help=(
            "Index the staging collection merge built, before it is promoted, and "
            "fail on any error. Without it, the live collection is indexed and an "
            "API failure only warns."
        ),
        action="store_true",
    )
    parser.add_argument(
        "--force-text",
        help=(
            "Drop and rebuild the full-text index (needed only when its fields or "
            "weights changed). Off by default; a plain reindex leaves it in place."
        ),
        action="store_true",
        dest="force_text",
    )
    parser.add_argument(
        "--env-file",
        "-e",
        help="File containing environment variables to be set before running.",
        default=".env",
    )
    args = parser.parse_args()

    load_dotenv(args.env_file)

    from infrastructure.config import Credentials, PipelineConfig
    from infrastructure.external.observatory_api import ObservatoryApiClient

    config = PipelineConfig.from_env()
    creds = Credentials.from_env().require("observatory_admin_token")

    client = ObservatoryApiClient(
        config.observatory_api_url, creds.observatory_admin_token
    )
    sys.exit(reindex(config, client, staging=args.staging, force_text=args.force_text))


if __name__ == "__main__":
    main()
