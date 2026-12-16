from application.services.integration.disambiguation.utils import (
    load_dict_from_jsonl,
    update_jsonl_record,
)
from application.services.integration.disambiguation.results import LLM_SKIPPED
from datetime import datetime


def generate_secondary_conflicts(disambiguated_blocks):
    """
    Create new conflict blocks from unresolved entries in disambiguated_blocks.
    """
    secondary_conflict = {}
    secondary_block = {}
    secondary_counter = 0

    for parent_id, record in disambiguated_blocks.items():
        if isinstance(record, dict):
            unmerged = record.get("unmerged_entries", [])
            resolution = record.get("resolution", None)
            if len(unmerged) > 1 and resolution not in (
                "manual_review_pending",
                LLM_SKIPPED,
            ):

                secondary_counter += 1
                new_id = f"{parent_id}_secondary_{secondary_counter}"
                secondary_conflict[new_id] = {
                    "remaining": [{"id": unmerged[0]}],  # use first as reference
                    "disconnected": [{"id": entry} for entry in unmerged[1:]],
                    "parent_block_id": parent_id,
                    "generated_at": datetime.now().isoformat(),
                }

                secondary_block[new_id] = {
                    "instances": [{"_id": entry} for entry in unmerged],
                    "parent_block_id": parent_id,
                    "generated_at": datetime.now().isoformat(),
                }

    return secondary_conflict, secondary_block


async def run_second_round(
    blocks,
    config,
    run_id,
    disambiguate_blocks_func,
    clients,
    repos,
    dry_run,
    no_llm=False,
    no_issues=False,
):
    """
    Loads existing disambiguation results and conflict blocks,
    generates second-round conflicts, and runs disambiguation again.
    """
    conflict_blocks_path = config.conflicts_json_path
    blocks_path = config.grouped_json_path

    # Load files
    disambiguated_blocks = load_dict_from_jsonl(config.disambiguated_blocks_path)
    conflict_blocks = load_dict_from_jsonl(conflict_blocks_path)

    # Generate secondary conflict blocks
    secondary_conflict, secondary_block = generate_secondary_conflicts(
        disambiguated_blocks
    )

    if not secondary_conflict:
        print("No secondary conflicts to process.")
        return disambiguated_blocks

    # Update conflict_blocks.json and  blocks with secondary round blocks
    conflict_blocks.update(secondary_conflict)
    blocks.update(secondary_block)

    for key in secondary_conflict:
        update_jsonl_record(conflict_blocks_path, key, secondary_conflict[key])
        update_jsonl_record(blocks_path, key, secondary_block[key])

    print(
        f"🔁 {len(secondary_conflict)} secondary conflict blocks generated and added."
    )

    # Re-run disambiguation on new conflicts
    updated_disambiguated_blocks = await disambiguate_blocks_func(
        conflict_blocks,
        blocks,
        config,
        run_id,
        clients,
        repos,
        dry_run=dry_run,
        no_llm=no_llm,
        no_issues=no_issues,
    )

    print("✅ Second round of disambiguation completed.")
    return updated_disambiguated_blocks
