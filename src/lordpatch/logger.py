"""Logging configuration with clean English output and safe UTF-8 console handling."""

from __future__ import annotations

import logging
import sys


LOGGER_NAME = "lordpatch"


class _CleanFormatter(logging.Formatter):
    """Minimal, scannable log formatter suitable for both CI and local terminals."""

    LEVEL_LABELS = {
        logging.DEBUG: "DEBUG",
        logging.INFO: "INFO ",
        logging.WARNING: "WARN ",
        logging.ERROR: "ERROR",
        logging.CRITICAL: "CRIT ",
    }

    def format(self, record: logging.LogRecord) -> str:
        label = self.LEVEL_LABELS.get(record.levelno, record.levelname)
        msg = record.getMessage()
        if record.exc_info:
            msg += "\n" + self.formatException(record.exc_info)
        return f"[{label}] {msg}"


def configure_console_encoding() -> None:
    """Ensure stdout and stderr handle UTF-8 cleanly on Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def setup_logger(*, verbose: bool = False) -> logging.Logger:
    """Configure and return the package logger."""
    configure_console_encoding()
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.propagate = False

    # Clear existing handlers to avoid duplicate output when called repeatedly
    if logger.handlers:
        logger.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    handler.setFormatter(_CleanFormatter())
    logger.addHandler(handler)

    return logger


def get_logger() -> logging.Logger:
    """Return the shared lordpatch logger."""
    return logging.getLogger(LOGGER_NAME)