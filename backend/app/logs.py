"""Application log: stdout for `docker logs`, plus a rotating file under the data dir.

Job output is stored in the database too, but that copy disappears when a job
is cleared or expires; the file keeps the history.
"""

import logging
import sys
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOGGER = "subsynclab"
FILE_NAME = "subsynclab.log"
_MARK = "_subsynclab_handler"
FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def log_file(data_dir: Path) -> Path:
    return data_dir / "logs" / FILE_NAME


def setup_logging(data_dir: Path, level: str = "INFO") -> None:
    """Idempotent: replaces any handlers a previous call installed."""
    logger = logging.getLogger(LOGGER)
    for h in [h for h in logger.handlers if getattr(h, _MARK, False)]:
        logger.removeHandler(h)
        h.close()
    logger.setLevel(level.upper())
    logger.propagate = False
    formatter = logging.Formatter(FORMAT)

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    try:
        path = log_file(data_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(path, maxBytes=2 * 1024 * 1024, backupCount=5,
                                            encoding="utf-8"))
    except OSError:  # an unwritable data dir must not stop the app; stderr still works
        logger.warning("cannot write log file under %s", data_dir)
    for h in handlers:
        h.setFormatter(formatter)
        setattr(h, _MARK, True)
        logger.addHandler(h)


def tail(path: Path, lines: int) -> str:
    if not path.is_file():
        return ""
    with open(path, encoding="utf-8", errors="replace") as f:
        return "".join(deque(f, maxlen=lines))
