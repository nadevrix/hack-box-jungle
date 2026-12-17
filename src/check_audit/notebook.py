"""What the AI does with the whole pile: see which notes tell the same problem.

Every tool writes in its own words, so code cannot compare the sentences. The model says which ones
are the same and writes one line with what all of them said. The list keeps one line for each problem.
What each tool wrote stays under that line, so nothing is lost.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from threading import Event, Lock, Thread

from openminion import Agent, ProviderError, TurnTimeoutError, tool

from . import quiet  # noqa: F401  (turns off a model call that loses finished answers)
from .models import ReviewedFinding, Severity

ORDER: dict[Severity, int] = {"critical": 0, "high": 1, "medium": 2, "low": 3}
# On Cortensor a good answer took from 40 to 300 seconds in our logs, and a lost one says nothing for
# seven minutes. So we do not hang up early: we ask again while the first one works, and the first
# good answer wins. A turn gets all the time that is left: OpenMinion asks again inside it, and with a
# shorter limit we lost a right answer by 21 seconds. When every machine is busy it says so at once, and then we have to wait.
TOTAL_SECONDS = 900
PAUSE_SECONDS = 25
STARTS = (0, 120, 240)  # when each of the three askers begins
MAX_LISTED = 25

_TASK = (
    'Inside its arguments, task_update is exactly: {"operation": "start", "expected_revision": 0, '
    '"user_quote": "Read the notebook.", "objective": "Read the notebook."}'
)


def _turn(
    name: str, instructions: str, message: str, button: Callable, done: Event, config_path: str,
    read: Callable[[str], None],
) -> bool:
    """One question with one button. False means the model gave no usable answer.

    Sometimes the model writes the right answer as text and never presses the button. ``read`` gets
    that text, and puts it through the same checks.
    """

    end = time.monotonic() + TOTAL_SECONDS

    def ask(wait: float) -> None:
        done.wait(wait)
        while not done.is_set() and time.monotonic() < end:
            started = time.monotonic()
            try:
                with Agent(
                    config_path=config_path, name=name, instructions=f"{instructions}\n{_TASK}", tools=[button]
                ) as agent:
                    result = agent.run(
                        message, timeout_seconds=max(1, end - started), cancel_event=done
                    )
                if not done.is_set():
                    read(result.text or "")
            except (ProviderError, TurnTimeoutError, RuntimeError):
                pass
            if time.monotonic() - started < PAUSE_SECONDS:
                done.wait(PAUSE_SECONDS)

    askers = [Thread(target=ask, args=(wait,), name=f"asker-{n}", daemon=True) for n, wait in enumerate(STARTS)]
    for asker in askers:
        asker.start()
    done.wait(TOTAL_SECONDS)
    answered = done.is_set()
    done.set()  # the others stop by themselves
    for asker in askers:
        asker.join(10)
    return answered


def _row(item: ReviewedFinding) -> str:
    finding = item.finding
    return f"{item.number}. [{finding.tool}] {finding.file}, line {finding.line}: {finding.title[:260]}"


def join_same(items: list[ReviewedFinding], config_path: str) -> list[ReviewedFinding]:
    """Put together the notes that tell the same problem. All the text of each tool is kept."""

    if len({i.finding.tool for i in items}) < 2:
        return items
    # Notes about the same file or page go side by side, so they fall in the same batch.
    near = sorted(items, key=lambda i: (i.finding.file.split("?")[0], i.finding.line, i.number))
    gone: set[int] = set()
    for start in range(0, len(near), MAX_LISTED):
        batch = near[start : start + MAX_LISTED]
        if len({i.finding.tool for i in batch}) < 2:
            continue
        for numbers, line in _ask_same(batch, config_path):
            same = [i for i in batch if i.number in numbers and i.number not in gone]
            if len({i.finding.tool for i in same}) < 2:
                continue  # two warnings of one tool are two problems: the tool already told them apart
            # The worst one leads, and among equals the one that says more.
            same.sort(key=lambda i: (ORDER[i.finding.tool_severity], -len(i.finding.title + i.finding.fix)))
            first, rest = same[0], same[1:]
            first.also = [i.finding for i in rest]
            first.joined = line if _only_from(line, same) else ""
            if not first.finding.fix:
                first.finding.fix = next((i.finding.fix for i in rest if i.finding.fix), "")
            gone |= {i.number for i in rest}
    return [i for i in items if i.number not in gone]


def _only_from(line: str, same: list[ReviewedFinding]) -> bool:
    """A name with a number in it (a version, a CVE, a path) must come from one of the tools."""

    said = " ".join(f"{i.finding.title} {i.finding.fix} {i.finding.file} {i.finding.line}" for i in same).lower()
    return bool(line) and all(word.strip(".,:;'\"`()").lower() in said for word in line.split() if re.search(r"\d", word))


def _ask_same(group: list[ReviewedFinding], config_path: str) -> list[tuple[set[int], str]]:
    known = {i.number for i in group}
    answer: list[tuple[set[int], str]] = []
    done, one = Event(), Lock()

    @tool(min_scope="READ_ONLY", idempotent=True)
    def submit_groups(groups: list[list[int]], lines: list[str]) -> str:
        """Send the groups of numbers that tell the same problem, and one line for each group. Send [] if there are none."""

        return check(groups, lines)

    def check(groups: list[list[int]], lines: list[str]) -> str:
        used: set[int] = set()
        clean = []
        for place, numbers in enumerate(groups):
            wanted = set(numbers)
            if not wanted <= known or wanted & used:
                return "Rejected: use only numbers from the list, and each number once."
            used |= wanted
            if len(wanted) > 1:
                line = " ".join(lines[place].split()) if place < len(lines) else ""
                clean.append((wanted, line[:400]))
        with one:  # two askers may finish together, and only the first one counts
            if not done.is_set():
                answer[:] = clean
                done.set()
        return "Saved. Reply: done."

    def read(text: str) -> None:
        try:
            data = json.loads(text[text.find("{") : text.rfind("}") + 1])
            groups = [[int(n) for n in row] for row in data["groups"]]
            check(groups, [str(line) for line in data.get("lines", [])])
        except (ValueError, KeyError, TypeError, AttributeError):
            pass

    _turn(
        "notebook",
        "You join notes from different security tools. Call the function submit_groups once. It is the only function.",
        "Read the notebook.\nDifferent tools looked at the same project and each wrote in its own words.\n"
        "Group the numbers that ask for the SAME change. Near topics are not the same problem.\n"
        "Some tools read the code and others visit the pages, so one problem can be seen from both sides.\n"
        "Send only groups of two or more. Leave out the notes that are alone.\n"
        "For each group write one line that has every detail of its notes and adds nothing new.\n"
        "Example: '1. Error in funds' and '2. Error in funds and payment' are the same, so "
        "groups [[1, 2]] and lines ['Error in funds and payment'].\n\n"
        + "\n".join(map(_row, group)),
        submit_groups, done, config_path, read,
    )
    return answer


def pile(findings: list) -> list[ReviewedFinding]:
    """One item for each rule in each file. This is the only joining that code does by itself."""

    seen: dict[str, ReviewedFinding] = {}
    for finding in findings:
        key = json.dumps([finding.goal, finding.rule, finding.file])
        if finding.goal in {"gitleaks", "trivy-secrets", "osv"}:
            key += f":{finding.line}:{finding.title}"  # every key and every library counts
        if key in seen:
            if finding.line not in seen[key].lines:
                seen[key].lines.append(finding.line)
            continue
        seen[key] = ReviewedFinding.model_construct(
            finding=finding, review=None, number=0, lines=[finding.line], also=[]
        )
    items = sorted(seen.values(), key=lambda i: ORDER[i.finding.tool_severity])
    for number, item in enumerate(items, 1):
        item.number = number
    return items
