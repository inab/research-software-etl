import logging

from infrastructure.external.gepeto import GepetoClient
from infrastructure.logging_config import setup_stage_logging


def test_stage_logging_writes_module_loggers_to_the_log_file(tmp_path):
    """Services log under their module names; the run's log file must see them."""
    log_file = tmp_path / "disambiguation.run.log"
    root = logging.getLogger()
    saved = (root.level, root.handlers[:])
    try:
        setup_stage_logging(logging.INFO, str(log_file))
        logging.getLogger("application.services.x").info("Enriching %s", "u")
        for handler in root.handlers:
            handler.flush()
    finally:
        for handler in root.handlers:
            handler.close()
        root.handlers[:] = saved[1]
        root.setLevel(saved[0])

    assert "Enriching u" in log_file.read_text()


def test_gepeto_requests_are_bounded_by_default():
    assert GepetoClient("key").timeout == GepetoClient.DEFAULT_TIMEOUT
