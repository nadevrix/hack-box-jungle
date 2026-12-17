from __future__ import annotations

import hashlib
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .catalog import BLADES, GOALS, PACKS, languages, unread, useful
from .engine import Minds, audit, join_later, minds_for
from .intake import REPO_URL, IntakeError, peek
from .jobs import Later, Line, LineFull, TooMany, Work
from .report import to_markdown
from .scanners import clean_leftovers, run_docker, run_local

COOKIE = "explorer"
LOOKS_EACH_MINUTE = 12
_SALT = secrets.token_bytes(16)
WEB = Path(__file__).parent / "web"
_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def _place(request: Request) -> str:
    """A mark for the address of a visitor. It changes with every start, and the address is not kept."""

    # Only the tunnel on this machine may say who is behind it.
    local = request.client is not None and request.client.host in {"127.0.0.1", "::1"}
    address = request.headers.get("cf-connecting-ip", "") if local else request.client.host if request.client else ""
    return hashlib.sha256(_SALT + address.encode()).hexdigest()[:16] if address else ""


def create_app(work: Work, data: Path, later: Later | None = None) -> FastAPI:
    app = FastAPI(title="Hack Box Jungle", docs_url=None, redoc_url=None, openapi_url=None)
    line = Line(work, data / "jobs", later)

    @app.middleware("http")
    async def secure(request: Request, call_next):
        # An account without a password: a random name that only this browser knows.
        known = request.cookies.get(COOKIE, "")
        request.state.owner = known if re.fullmatch(r"[\w-]{32}", known) else secrets.token_urlsafe(24)
        response = await call_next(request)
        response.headers.update(_HEADERS)
        if request.state.owner != known:
            response.set_cookie(
                COOKIE, request.state.owner, max_age=365 * 86400, httponly=True, samesite="lax",
                secure=request.url.scheme == "https",
            )
        return response

    def view(job) -> dict:
        # The evidence stays here: logs and pages of a project are not for the browser.
        hidden = {"owner": True, "place": True, "tries": True, "raw": True, "results": {"__all__": {"items": {"__all__": {"finding": {"evidence"}, "also": {"__all__": {"evidence"}}}}}}}
        return {**job.model_dump(exclude=hidden), "ahead": line.ahead(job)}

    def find(job_id: str):
        job = line.get(job_id)
        if job is None:
            raise HTTPException(404, "That report does not exist or was deleted.")
        return job

    @app.post("/api/audits", status_code=202)
    def create(
        request: Request,
        goals: Annotated[list[str], Form()],
        repo: Annotated[str, Form()] = "",
    ) -> dict:
        wanted = [name for name in BLADES if name in goals]
        if not wanted:
            raise HTTPException(422, "Choose at least one goal.")
        # Only GitHub links: a path typed here must never reach the disk.
        source = repo.strip()
        if not REPO_URL.fullmatch(source):
            raise HTTPException(422, "Paste a public link like https://github.com/owner/project.")
        name = re.sub(r"(\.git)?/?$", "", source).split("/", 3)[3]
        try:
            return view(line.add(source, name, wanted, request.state.owner, _place(request)))
        except TooMany:
            raise HTTPException(429, "You already have 2 projects in line. Wait for one to finish.") from None
        except LineFull:
            raise HTTPException(503, "The line is full. Try again in a few minutes.") from None

    @app.get("/api/packs")
    def packs() -> list[dict]:
        return [
            {"id": pack, "goals": [
                {"id": g.id, "tool": g.tool, "blades": g.blade_ids()} for g in GOALS.values() if g.pack == pack
            ]}
            for pack in PACKS
        ]

    looked: dict[str, dict] = {}
    hands = threading.BoundedSemaphore(4)
    times: dict[str, list[float]] = {}

    @app.get("/api/look")
    def look(repo: str, request: Request) -> dict:
        """What is this project made of, so that only the tools that fit are offered."""

        source = repo.strip()
        if not REPO_URL.fullmatch(source):
            raise HTTPException(422, "Paste a public link like https://github.com/owner/project.")
        if source not in looked:
            who, now = _place(request) or request.state.owner, time.monotonic()
            recent = [at for at in times.get(who, []) if now - at < 60]
            if len(recent) >= LOOKS_EACH_MINUTE or not hands.acquire(timeout=10):
                raise HTTPException(429, "Too many links at once. Wait a minute.")
            if len(times) > 1000:
                times.clear()
            times[who] = [*recent, now]
            try:
                files = peek(source)
            except IntakeError as exc:
                raise HTTPException(422, str(exc)) from None
            finally:
                hands.release()
            if not files:
                raise HTTPException(422, "That repo is empty.")
            if len(looked) > 200:
                looked.clear()
            looked[source] = {"languages": languages(files), "unread": unread(files), "useful": useful(files)}
        return looked[source]

    @app.get("/api/mine")
    def mine(request: Request) -> dict:
        jobs = [view(job) for job in line.of(request.state.owner)]
        return {"jobs": jobs, "in_line": line.waiting()}

    @app.get("/api/audits/{job_id}")
    def read(job_id: str) -> dict:
        return view(find(job_id))

    @app.get("/api/audits/{job_id}/report.md")
    def report(job_id: str) -> PlainTextResponse:
        job = find(job_id)
        if job.state != "done":
            raise HTTPException(409, "The report is not ready yet.")
        return PlainTextResponse(
            to_markdown(job.name, job.results, job.unread), media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="jungle-report.md"'},
        )

    @app.get("/")
    @app.get("/choose")
    @app.get("/line")
    @app.get("/answers")
    @app.get("/r/{job_id}")
    def page(job_id: str = "") -> FileResponse:
        return FileResponse(WEB / "index.html")

    app.mount("/", StaticFiles(directory=WEB), name="web")
    return app


def main() -> None:
    import uvicorn

    config = os.environ.get("CHECK_CONFIG", ".openminion/agents.json")
    if not Path(config).is_file():
        raise SystemExit(f"No model configured. Run check-configure first ({config} is missing).")
    model = os.environ.get("CHECK_MODEL_NAME", "the configured model")
    runner = run_local if os.environ.get("CHECK_RUNNER") == "local" else run_docker

    if runner is run_docker:
        clean_leftovers()
    minds = minds_for(config, model)

    def work(job, source, progress):
        # The tools take a minute or two. The AI works on the finished report, so nobody waits for it.
        return audit(source, job.goals, Minds(), run=runner, progress=progress)

    uvicorn.run(
        create_app(work, Path(os.environ.get("CHECK_DATA", "data")), lambda results: join_later(results, minds)),
        host=os.environ.get("CHECK_HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
        access_log=False,  # addresses of visitors are not kept
    )


if __name__ == "__main__":
    main()
