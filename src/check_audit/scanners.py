"""Run each tool and turn its output into findings. No AI here."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from .models import Finding

RULES = Path(__file__).parent / "rules"
TIMEOUT = 180
Runner = Callable[[list[str], Path, bool], "subprocess.CompletedProcess[str]"]


class ScanError(RuntimeError):
    """The tool did not finish, so the check has no answer."""


def run_local(
    command: list[str], project: Path, network: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run a tool that only reads files, without passing on our own secrets."""

    env = {"PATH": os.environ.get("PATH", ""), "HOME": "/nonexistent"}
    try:
        return subprocess.run(
            command, cwd=project, env=env, capture_output=True, text=True,
            timeout=TIMEOUT, check=False,
        )
    except FileNotFoundError as exc:
        raise ScanError(f"{command[0]} is not installed.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ScanError(f"{command[0]} ran out of time.") from exc


def run_docker(
    command: list[str], project: Path, network: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run a tool in a throwaway container: read-only, small limits, and no network by default."""

    mapped = [part.replace(str(RULES), "/rules") for part in command]
    return run_local(
        [
            "docker", "run", "--rm", "--network", "bridge" if network else "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", "256", "--memory", "1200m", "--memory-swap", "1200m", "--cpus", "2",
            "--tmpfs", "/tmp:size=256m", "--user", "65534:65534",
            "-v", f"{project.resolve()}:/project:ro", "-v", f"{RULES}:/rules:ro",
            "-w", "/project", "check-tools:0.2.0", *mapped,
        ],
        project,
    )


def read_json(text: str, tool: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ScanError(f"{tool} returned something unreadable.") from exc


def clean_path(path: str) -> str:
    return path.removeprefix("/project/").removeprefix("./")


def scan_secrets(project: Path, run: Runner = run_local) -> tuple[list[Finding], set[str]]:
    """Return the leaks, plus the raw values so they can be masked everywhere."""

    done = run(
        [
            "gitleaks", "dir", ".", "--no-banner", "--exit-code", "0", "-f", "json",
            "-r", "-", "--config", str(RULES / "gitleaks.toml"),
            "--ignore-gitleaks-allow", "--gitleaks-ignore-path", "/nonexistent",
        ],
        project, False,
    )
    if done.returncode != 0:
        raise ScanError(f"Gitleaks stopped with code {done.returncode}.")
    rows = read_json(done.stdout, "Gitleaks") or []
    findings = [
        Finding(
            id=f"gitleaks-{index}", tool="Gitleaks", goal="gitleaks", rule=row["RuleID"],
            title=row["Description"], file=clean_path(row["File"]), line=row["StartLine"],
            tool_severity="high",
        )
        for index, row in enumerate(rows, 1)
    ]
    return findings, {row["Secret"] for row in rows if row.get("Secret")}


def mask(text: str, secrets: set[str]) -> str:
    for secret in sorted(secrets, key=len, reverse=True):
        text = text.replace(secret, "[SECRET HIDDEN]")
    return text
