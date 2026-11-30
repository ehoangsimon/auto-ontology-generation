"""Long steps as background jobs: Cloud Tasks in production, its emulator locally, a thread otherwise.

One job at a time per project, recorded in `<project>/job.json`, so any API instance can report it.
- ONTOGEN_TASKS_QUEUE=projects/<p>/locations/<l>/queues/<q> and ONTOGEN_WORKER_URL=<base url of this API>:
  each job becomes an HTTP task calling POST {WORKER_URL}/tasks/run.
- CLOUD_TASKS_EMULATOR_HOST=localhost:8123 additionally points the client at a local emulator.
- Neither set: the job runs in a thread of this process (development).

A task that times out or fails is retried by Cloud Tasks; every finished model answer is cached on
disk, so a retry only pays for what is missing.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal

from pydantic import BaseModel

from . import runlog

Status = Literal["queued", "running", "done", "failed"]


class Job(BaseModel):
    id: str
    step: str
    label: str
    status: Status = "queued"
    queued_at: str
    started_at: str = ""
    finished_at: str = ""
    error: str = ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def path(project_dir: Path) -> Path:
    return project_dir / "job.json"


def read(project_dir: Path) -> Job | None:
    p = path(project_dir)
    try:
        return Job.model_validate_json(p.read_text(encoding="utf-8")) if p.exists() else None
    except ValueError:
        return None


def write(project_dir: Path, job: Job) -> None:
    tmp = path(project_dir).with_suffix(".tmp")
    tmp.write_text(job.model_dump_json(indent=1), encoding="utf-8")
    tmp.replace(path(project_dir))


def busy(project_dir: Path) -> bool:
    j = read(project_dir)
    return bool(j and j.status in ("queued", "running"))


def execute(project_dir: Path, job_id: str, work: Callable[[], object]) -> Job:
    """Run a job's work and record its outcome. Called by the worker endpoint or the local thread."""
    job = read(project_dir)
    if not job or job.id != job_id:
        raise LookupError("unknown job")
    if job.status == "done":
        return job  # a duplicate delivery
    log = runlog.project_logger(project_dir)
    job.status, job.started_at, job.error = "running", _now(), ""
    write(project_dir, job)
    begun = time.time()
    log.info("▶ %s", job.label)
    try:
        work()
    except Exception as err:  # reported to the page, kept in the log
        job.status, job.error = "failed", str(err)
        log.error("✗ arrêt après %d s : %s", time.time() - begun, err)
    else:
        job.status = "done"
        log.info("■ terminé en %d s", time.time() - begun)
    job.finished_at = _now()
    write(project_dir, job)
    return job


def enqueue(project: str, project_dir: Path, step: str, label: str, work: Callable[[], object]) -> Job:
    if busy(project_dir):
        raise RuntimeError("une étape est déjà en cours sur ce projet")
    job = Job(id=uuid.uuid4().hex[:12], step=step, label=label, queued_at=_now())
    write(project_dir, job)
    queue, worker = os.getenv("ONTOGEN_TASKS_QUEUE"), os.getenv("ONTOGEN_WORKER_URL")
    if queue and worker:
        try:
            _cloud_task(queue, worker.rstrip("/") + "/tasks/run", {"project": project, "step": step, "job": job.id})
        except Exception as err:
            job.status, job.error, job.finished_at = "failed", f"la tâche n'a pas pu être créée : {err}", _now()
            write(project_dir, job)
            raise
    else:
        threading.Thread(target=execute, args=(project_dir, job.id, work), daemon=True).start()
    return job


def _cloud_task(queue: str, url: str, payload: dict) -> None:
    from google.cloud import tasks_v2  # optional dependency: pip install ontogen[gcp]
    from google.protobuf import duration_pb2

    emulator = os.getenv("CLOUD_TASKS_EMULATOR_HOST")
    if emulator:
        import grpc
        from google.cloud.tasks_v2.services.cloud_tasks.transports import CloudTasksGrpcTransport

        client = tasks_v2.CloudTasksClient(transport=CloudTasksGrpcTransport(channel=grpc.insecure_channel(emulator)))
    else:
        client = tasks_v2.CloudTasksClient()
    request: dict = {"http_method": tasks_v2.HttpMethod.POST, "url": url,
                     "headers": {"Content-Type": "application/json"}, "body": json.dumps(payload).encode()}
    account = os.getenv("ONTOGEN_TASKS_SERVICE_ACCOUNT")
    if account:  # production: the worker checks this identity token
        request["oidc_token"] = {"service_account_email": account, "audience": url.rsplit("/tasks/", 1)[0]}
    client.create_task(parent=queue, task={
        "http_request": request,
        "dispatch_deadline": duration_pb2.Duration(seconds=1800),  # the Cloud Tasks maximum for HTTP targets
    })
