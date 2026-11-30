"""Long steps run in a thread, so the page can show progress and survive a refresh."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field


@dataclass
class Job:
    label: str
    ok: str
    thread: threading.Thread | None = None
    result: object = None
    error: Exception | None = None
    started: float = field(default_factory=time.time)

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    @property
    def elapsed(self) -> str:
        s = int(time.time() - self.started)
        return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


def start(registry: dict[str, Job], key: str, label: str, ok: str, fn, log) -> Job:
    if key in registry and registry[key].running:
        raise RuntimeError("une étape est déjà en cours sur ce projet")
    job = Job(label, ok)

    def work() -> None:
        log.info("▶ %s", label)
        try:
            job.result = fn()
            log.info("■ terminé en %s", job.elapsed)
        except Exception as err:  # reported to the user by the page, and kept in the log
            job.error = err
            log.error("✗ arrêt après %s : %s", job.elapsed, err)

    job.thread = threading.Thread(target=work, daemon=True)
    registry[key] = job
    job.thread.start()
    return job
