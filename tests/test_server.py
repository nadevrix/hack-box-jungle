import threading
import time

import pytest
from fastapi.testclient import TestClient

from check_audit.jobs import MAX_WAITING
from check_audit.engine import Report
from check_audit.models import CheckResult
from check_audit.server import create_app

REPO = "https://github.com/owner/project"


@pytest.fixture
def site(tmp_path):
    gate, calls = threading.Event(), []

    def work(job, source, progress):
        gate.wait(5)
        calls.append(source)
        return Report([CheckResult(check="secrets", outcome="pass", summary="ok")])

    return TestClient(create_app(work, tmp_path)), gate, calls


def finish(client, job_id):
    for _ in range(100):
        job = client.get(f"/api/audits/{job_id}").json()
        if job["state"] not in {"waiting", "running"}:
            return job
        time.sleep(0.02)
    raise AssertionError("never finished")


def visitor(client):
    """Someone else, with no cookie yet."""

    return TestClient(client.app, client=("127.0.0.1", 1))


def test_projects_wait_in_order(site):
    client, gate, _ = site
    jobs = [visitor(client).post("/api/audits", data={"repo": REPO, "goals": ["gitleaks.other"]}).json() for _ in range(3)]
    assert client.get(f"/api/audits/{jobs[2]['id']}").json()["ahead"] == 2
    gate.set()
    assert finish(client, jobs[2]["id"])["state"] == "done"
    assert "CLEAR" in client.get(f"/api/audits/{jobs[2]['id']}/report.md").text


@pytest.mark.parametrize("bad", [
    "/etc", "../x.zip", "file:///etc/passwd", "http://127.0.0.1/a/b", "", "project", "owner/project",
    "https://gitlab.com/owner/project", "https://github.com/owner", "https://github.com/owner/..",
    "http://github.com/owner/project", "https://github.com/owner/project/tree/main",
    "https://github.com.evil.example/owner/project", "https://evil.example/https://github.com/owner/project",
    "https://user@github.com/owner/project", "https://github.com/owner/project?x=1",
    "https://github.com/owner/project --upload-pack=x", "git@github.com:owner/project.git",
])
def test_anything_but_a_github_project_is_refused(site, bad):
    client, _, calls = site
    assert client.get("/api/look", params={"repo": bad}).status_code == 422
    assert client.post("/api/audits", data={"repo": bad, "goals": ["gitleaks.other"]}).status_code == 422
    assert calls == []


def test_full_line_says_so(site):
    client, gate, _ = site
    codes = [
        visitor(client).post("/api/audits", data={"repo": REPO, "goals": ["gitleaks.other"]}).status_code
        for _ in range(MAX_WAITING + 3)
    ]
    gate.set()
    assert codes[0] == 202 and codes[-1] == 503


def test_each_visitor_sees_only_their_projects(site):
    client, gate, _ = site
    gate.set()
    client.post("/api/audits", data={"repo": REPO, "goals": ["gitleaks.other"]})
    assert len(client.get("/api/mine").json()["jobs"]) == 1
    stranger = TestClient(client.app)
    assert stranger.get("/api/mine").json()["jobs"] == []
    assert "owner" not in client.get("/api/mine").json()["jobs"][0]


def test_unknown_goals_are_refused(site):
    client, _, _ = site
    assert client.post("/api/audits", data={"repo": REPO, "goals": ["nope"]}).status_code == 422
    assert all(pack["goals"] for pack in client.get("/api/packs").json())


def test_finished_checks_show_while_the_rest_goes_on(tmp_path):
    go = threading.Event()

    def work(job, source, progress):
        first = CheckResult(check="secrets", outcome="pass", summary="ok")
        progress(first)
        progress("judge|2/5 app.py")
        go.wait(5)
        return Report([first])

    client = TestClient(create_app(work, tmp_path))
    job_id = client.post("/api/audits", data={"repo": REPO, "goals": ["gitleaks.other", "bandit.sql"]}).json()["id"]
    for _ in range(100):
        job = client.get(f"/api/audits/{job_id}").json()
        if job["step"]:
            break
        time.sleep(0.02)
    assert (job["state"], job["step"], job["results"][0]["check"]) == ("running", "judge|2/5 app.py", "secrets")
    go.set()


def test_one_visitor_cannot_fill_the_line(site):
    client, gate, _ = site
    send = {"data": {"repo": REPO, "goals": ["gitleaks.other"]}}
    assert [client.post("/api/audits", **send).status_code for _ in range(3)] == [202, 202, 429]
    assert visitor(client).post("/api/audits", **send).status_code == 202
    gate.set()


def test_the_same_address_without_a_cookie_counts_as_one(tmp_path):
    gate = threading.Event()
    app = create_app(lambda *_: gate.wait(5), tmp_path)
    send = {"data": {"repo": REPO, "goals": ["gitleaks.other"]}, "headers": {"cf-connecting-ip": "203.0.113.7"}}
    codes = [TestClient(app, client=("127.0.0.1", 1)).post("/api/audits", **send) for _ in range(3)]
    assert [c.status_code for c in codes] == [202, 202, 429] and "place" not in codes[0].json()
    gate.set()


def test_the_ai_tries_again_when_nobody_is_waiting(tmp_path, monkeypatch):
    monkeypatch.setattr("check_audit.jobs.REST_SECONDS", 0)
    tries = []

    def later(results):
        tries.append(1)
        return None if len(tries) < 2 else [results[0].model_copy(update={"summary": "joined"})]

    result = CheckResult(check="secrets", outcome="pass", summary="repeated")
    app = create_app(lambda *_: Report([result], joined=False), tmp_path, later)
    client = TestClient(app)
    job_id = client.post("/api/audits", data={"repo": REPO, "goals": ["gitleaks.other"]}).json()["id"]
    assert finish(client, job_id)["joined"] is False
    for _ in range(200):
        job = client.get(f"/api/audits/{job_id}").json()
        if job["joined"]:
            break
        time.sleep(0.1)
    assert job["results"][0]["summary"] == "joined" and len(tries) == 2
