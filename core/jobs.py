"""A small in-process job runner for slow operations (server runs, generation).

Bounded on purpose: two workers, a short queue, and a capped history. Jobs do
not survive a restart; their results are also saved as evidence by the service.
"""

from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from knowledge.versioning.models import utcnow

MAX_PENDING = 8
MAX_HISTORY = 200
FINISHED = ("done", "error")


@dataclass
class Job:
    id: str
    kind: str
    status: str = "queued"  # queued | running | done | error
    created_at: str = field(default_factory=utcnow)
    events: list[dict[str, Any]] = field(default_factory=list)
    result: Any = None
    error: str | None = None
    started: float | None = None
    seconds: float | None = None

    def to_json(self, *, with_result: bool = True) -> dict[str, Any]:
        d = {"id": self.id, "kind": self.kind, "status": self.status, "created_at": self.created_at,
             "seconds": self.seconds, "events": self.events, "error": self.error}
        if with_result:
            d["result"] = self.result
        return d


class JobQueueFull(RuntimeError):
    pass


class JobManager:
    def __init__(self, workers: int = 2) -> None:
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="minebrain-job")
        self._jobs: dict[str, Job] = {}
        self._changed = threading.Condition()

    def submit(self, kind: str, fn: Callable[[Callable[[dict[str, Any]], None]], Any]) -> Job:
        """`fn` receives an `emit(event)` callback for progress."""
        with self._changed:
            if sum(j.status not in FINISHED for j in self._jobs.values()) >= MAX_PENDING:
                raise JobQueueFull("too many jobs are waiting; try again later")
            job = Job(uuid.uuid4().hex[:12], kind)
            self._jobs[job.id] = job
            for old in [j.id for j in self._jobs.values() if j.status in FINISHED][:-MAX_HISTORY]:
                del self._jobs[old]

        def emit(event: dict[str, Any]) -> None:
            with self._changed:
                job.events.append(event)
                self._changed.notify_all()

        def run() -> None:
            job.started = time.monotonic()
            job.status = "running"
            emit({"stage": "running"})
            try:
                job.result = fn(emit)
                status = "done"
            except (ValueError, LookupError) as e:  # refusals carry client-safe messages
                job.error, status = str(e), "error"
            except Exception as e:  # anything else: report the type, keep details out of the API
                job.error, status = f"internal error: {type(e).__name__}: {str(e)[:300]}", "error"
            job.seconds = round(time.monotonic() - job.started, 2)
            with self._changed:
                job.status = status
                job.events.append({"stage": status})
                self._changed.notify_all()

        self._pool.submit(run)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def recent(self, limit: int = 30) -> list[Job]:
        return list(self._jobs.values())[-limit:][::-1]

    def wait_events(self, job: Job, after: int, timeout: float = 15.0) -> tuple[list[dict[str, Any]], bool]:
        """Block until there are events past `after` or the job finishes."""
        with self._changed:
            self._changed.wait_for(lambda: len(job.events) > after or job.status in FINISHED, timeout)
            return job.events[after:], job.status in FINISHED
