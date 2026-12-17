"""The waiting line: one project at a time, so a small server never fills up."""

from __future__ import annotations

import logging
import queue
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from .intake import IntakeError
from .engine import Report
from .models import CheckResult

log = logging.getLogger(__name__)
MAX_WAITING = 20
MAX_EACH = 2  # projects of one visitor in the line at the same time
KEEP = 200
Later = Callable[[list[CheckResult]], list[CheckResult] | None]
MAX_TRIES = 8
# A question we hang up on keeps its place on Cortensor for about 15 minutes, so we let the places empty.
REST_SECONDS = 1200
Work = Callable[["Job", str, Callable[[str | CheckResult], None]], Report]


class LineFull(RuntimeError):
    pass


class TooMany(LineFull):
    """This visitor already has projects waiting."""


class Job(BaseModel):
    id: str
    owner: str = ""
    place: str = ""  # a mark of the address it came from, to be fair with the line
    name: str
    goals: list[str]
    state: str = "waiting"  # waiting, running, done, refused, broken
    step: str = ""
    message: str = ""
    created: float
    finished: float | None = None
    results: list[CheckResult] = []
    unread: dict[str, int] = {}
    joined: bool = True  # False while the AI still has to join the repeated lines
    tries: int = 0


class Line:
    def __init__(self, work: Work, folder: Path, later: Later | None = None) -> None:
        self._work, self._folder, self._later = work, folder, later
        self._rest = time.monotonic() + REST_SECONDS  # no second tries before this moment
        folder.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, Job] = {}
        self._sources: dict[str, str] = {}
        self._queue: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        saved = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime)
        for path in saved[:-KEEP]:
            path.unlink()
        for path in saved[-KEEP:]:
            try:
                job = Job.model_validate_json(path.read_text("utf-8"))
            except ValueError:
                continue  # written by an older version: kept on disk, not shown
            self._jobs[job.id] = job
        threading.Thread(target=self._run, name="check-line", daemon=True).start()

    def add(self, source: str, name: str, goals: list[str], owner: str, place: str = "") -> Job:
        with self._lock:
            mine = [
                job for job in self._jobs.values()
                if job.state in {"waiting", "running"} and (job.owner == owner or (place and job.place == place))
            ]
            if len(mine) >= MAX_EACH:
                raise TooMany
            if self._queue.qsize() >= MAX_WAITING:
                raise LineFull
            job = Job(
                id=secrets.token_urlsafe(12), owner=owner, place=place, name=name, goals=goals,
                created=time.time()
            )
            self._jobs[job.id] = job
            self._sources[job.id] = source
            self._queue.put(job.id)
            return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def of(self, owner: str) -> list[Job]:
        """Newest first. Nobody sees projects of someone else."""

        mine = [job for job in list(self._jobs.values()) if owner and job.owner == owner]
        return sorted(mine, key=lambda job: job.created, reverse=True)

    def waiting(self) -> int:
        return sum(job.state in {"waiting", "running"} for job in list(self._jobs.values()))

    def ahead(self, job: Job) -> int:
        """How many projects go before this one."""

        if job.state != "waiting":
            return 0
        return sum(
            other.state in {"waiting", "running"} and other.created < job.created
            for other in list(self._jobs.values())
        )

    def _run(self) -> None:
        while True:
            try:
                job = self._jobs[self._queue.get(timeout=5)]
            except queue.Empty:
                try:
                    self._try_again()
                except Exception:
                    log.exception("A second try stopped")  # the line must go on
                continue
            source = self._sources.pop(job.id)
            job.state = "running"

            def step(news: str | CheckResult, job: Job = job) -> None:
                if isinstance(news, CheckResult):
                    job.results = [*job.results, news]
                else:
                    job.step = news

            try:
                report = self._work(job, source, step)
                job.results, job.unread, job.joined = report.results, report.unread, report.joined
                job.state = "done"
            except IntakeError as exc:
                job.state, job.message = "refused", str(exc)
            except Exception:
                log.exception("Audit %s stopped", job.id)
                job.state = "broken"
                job.message = "Something failed on our side. Nothing was decided about your project."
            finally:
                job.step, job.finished = "", time.time()
                self._save(job)

    def _save(self, job: Job) -> None:
        try:
            (self._folder / f"{job.id}.json").write_text(job.model_dump_json(), "utf-8")
        except (OSError, ValueError):
            log.exception("Audit %s could not be saved", job.id)  # the line must go on

    def _try_again(self) -> None:
        """Nobody is waiting: ask the AI again about a report that still has repeated lines."""

        if self._later is None or time.monotonic() < self._rest:
            return
        late = [j for j in list(self._jobs.values()) if j.state == "done" and not j.joined and j.tries < MAX_TRIES]
        if not late:
            return
        job = min(late, key=lambda j: (j.tries, j.created))
        job.tries += 1
        try:
            results = self._later(job.results)
        except Exception:
            log.exception("Audit %s could not be joined", job.id)
            results = None
        if results is not None:
            job.results, job.joined = results, True
        self._save(job)
        self._rest = time.monotonic() + REST_SECONDS if results is None else 0.0
