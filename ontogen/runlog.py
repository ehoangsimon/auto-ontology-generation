"""Run logs: one `run.log` per project, and the terminal. Never contains document text or keys."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

ROOT = "ontogen"
_FORMAT = logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S")


def _once(logger: logging.Logger, name: str, make) -> None:
    if not any(h.name == name for h in logger.handlers):
        h = make()
        h.name = name
        h.setFormatter(_FORMAT)
        logger.addHandler(h)


def project_logger(directory: Path) -> logging.Logger:
    directory = Path(directory).resolve()
    root = logging.getLogger(ROOT)
    root.setLevel(logging.INFO)
    root.propagate = False
    _once(root, "terminal", lambda: logging.StreamHandler(sys.stderr))
    # keyed on the full path: two folders may share a name
    log = logging.getLogger(f"{ROOT}.{str(directory).replace('.', '_')}")
    path = directory / "run.log"
    _once(log, str(path), lambda: logging.FileHandler(path, encoding="utf-8", delay=True))
    return log


def of(llm) -> logging.Logger:
    return getattr(llm, "log", None) or logging.getLogger(ROOT)


def tail(directory: Path, lines: int = 200) -> list[str]:
    path = Path(directory) / "run.log"
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:] if path.exists() else []
