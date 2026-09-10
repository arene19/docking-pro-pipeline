"""Central logging configuration for Arene Docking."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from docking_pro.paths import rel

_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | [%(run_id)s] %(message)s"
_LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"
_ROTATE_MAX_BYTES = 5 * 1024 * 1024
_ROTATE_BACKUP_COUNT = 3

_run_context_filter: logging.Filter | None = None


class _RunContextFilter(logging.Filter):
    """Inject run_id and station_id into every log record."""

    def __init__(self) -> None:
        super().__init__()
        self.run_id = "-"
        self.station_id = "-"

    def filter(self, record: logging.LogRecord) -> bool:
        record.run_id = self.run_id or "-"
        record.station_id = self.station_id or "-"
        return True


def _get_run_context_filter() -> _RunContextFilter:
    global _run_context_filter
    if _run_context_filter is None:
        _run_context_filter = _RunContextFilter()
    return _run_context_filter


def set_run_context(run_id: str | None = None, station_id: str | None = None) -> None:
    """Set run/station identifiers included in log output via a logging.Filter."""
    configure_logging()
    filt = _get_run_context_filter()
    if run_id is not None:
        filt.run_id = run_id or "-"
    if station_id is not None:
        filt.station_id = station_id or "-"
    root = logging.getLogger()
    if filt not in root.filters:
        root.addFilter(filt)


def configure_logging(
    level: int = logging.INFO,
    log_file: str | Path | None = None,
    *,
    rotate: bool = True,
) -> None:
    """Configure root logger with console and optional file handlers."""
    root = logging.getLogger()
    if root.handlers:
        return

    root.setLevel(level)
    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_LOG_DATEFMT)
    context_filter = _get_run_context_filter()

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    console.addFilter(context_filter)
    root.addHandler(console)

    target = Path(log_file) if log_file else rel("logs", "docking_pro.log")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if rotate:
            file_handler: logging.Handler = RotatingFileHandler(
                target,
                maxBytes=_ROTATE_MAX_BYTES,
                backupCount=_ROTATE_BACKUP_COUNT,
                encoding="utf-8",
            )
        else:
            file_handler = logging.FileHandler(target, encoding="utf-8")
        file_handler.setFormatter(formatter)
        file_handler.addFilter(context_filter)
        root.addHandler(file_handler)
    except OSError as exc:
        logging.getLogger(__name__).warning("Could not write log file %s: %s", target, exc)


def get_logger(name: str) -> logging.Logger:
    """Return a named logger, configuring handlers on first use."""
    configure_logging()
    return logging.getLogger(name)
