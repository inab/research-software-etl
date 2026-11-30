import logging
import sys

# Define log format
LOG_FORMAT = "%(asctime)s - %(levelname)s - %(name)s - %(message)s"


def resolve_level(name: str | None, default: int = logging.INFO) -> int:
    """Map a level name (e.g. ``"INFO"``, ``"debug"``) to a ``logging`` constant.

    Pure — the CLI reads ``LOG_LEVEL`` from the environment and passes the string
    here, keeping env access at the adapter layer. Unknown names fall back to
    ``default``.
    """
    if not name:
        return default
    return getattr(logging, name.upper(), default)


def setup_logging(level: int = logging.DEBUG):
    """Configure logging for the application (console-only).

    ``level`` sets the verbosity of both the ``rs-etl-pipeline`` logger and its
    console handler. The CLI derives it from the ``LOG_LEVEL`` env var; because
    ``rsetl run`` executes each stage as a subprocess, that env var applies to the
    whole pipeline.
    """
    logger = logging.getLogger("rs-etl-pipeline")
    logger.setLevel(level)
    logging.getLogger("bibtexparser").setLevel(logging.WARNING)

    # Remove any existing handlers to avoid duplicate logs
    if logger.hasHandlers():
        logger.handlers.clear()

    # Console Handler (for terminal/GitLab CI/CD or local dev)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_formatter = logging.Formatter(LOG_FORMAT)
    console_handler.setFormatter(console_formatter)

    # Attach handler to the logger
    logger.addHandler(console_handler)

    return logger


def setup_stage_logging(level: int = logging.INFO, log_file: str | None = None):
    """Configure the root logger for a stage subprocess: stdout, plus ``log_file``
    when given.

    Root, not ``rs-etl-pipeline``: services log under their module names
    (``logging.getLogger(__name__)``), which a named logger's handlers never see.
    The file is appended to, so a resumed run keeps the earlier attempt's lines.
    """
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(level=level, format=LOG_FORMAT, handlers=handlers, force=True)
    logging.getLogger("bibtexparser").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
