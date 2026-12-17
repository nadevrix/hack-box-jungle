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
from pathlib import Path
from threading import Event, Lock, Thread

from openminion import Agent, ProviderError, TurnTimeoutError, tool

from . import quiet  # noqa: F401  (turns off a model call that loses finished answers)
from .models import ReviewedFinding, Severity

ORDER: dict[Severity, int] = {"critical": 0, "high": 1, "medium": 2, "low": 3}
# Two models work in turns, each on what it does well. One compares and answers in plain text. The
# other one has the hands: it reads that answer and presses the button that writes it in the list.
# On Cortensor a good answer took from 15 to 300 seconds in our logs, and a lost one says nothing for
# seven minutes. So we do not hang up early: we ask again while the first one works, and the first
# good answer wins. When every machine is busy it says so at once, and then we have to wait.
# If nobody answers in this time, the report comes out with its repeated lines, and the waiting line
# tries again later, when it has nothing else to do (see jobs.py).
COMPARE_SECONDS = 300
HANDS_SECONDS = 300
PAUSE_SECONDS = 25
# When each asker begins. Silence does not say if a model is thinking or lost, so the same question
# goes out again: soon for the fast model, later for the slow one.
# Not more than two: a question we leave behind keeps one of the few places of the model.
COMPARE_STARTS = (0, 90)
HANDS_STARTS = (0, 180)
MAX_LISTED = 25
COMPARER = "comparer.json"  # its config sits next to the main one

_TASK = (
    'Inside its arguments, task_update is exactly: {"operation": "start", "expected_revision": 0, '
    '"user_quote": "Read the notebook.", "objective": "Read the notebook."}'
)


def _turn(
    name: str, instructions: str, message: str, buttons: list[Callable], done: Event, config_path: str,
    read: Callable[[str], None], seconds: float, starts: tuple[int, ...],
) -> bool:
    """One question, asked again until ``done`` or until the time is over.

    Sometimes a model writes the right answer as text and never presses the button. ``read`` gets
    that text, and puts it through the same checks.
    """

    end = time.monotonic() + seconds

    def ask(wait: float) -> None:
        done.wait(wait)
        pause = PAUSE_SECONDS
        while not done.is_set() and time.monotonic() < end:
            started = time.monotonic()
            try:
                with Agent(config_path=config_path, name=name, instructions=instructions, tools=buttons) as agent:
                    # All the time that is left: OpenMinion asks again inside a turn, and with a shorter
                    # limit we lost a right answer by 21 seconds.
                    result = agent.run(message, timeout_seconds=max(1, end - started), cancel_event=done)
                if not done.is_set():
                    read(result.text or "")
            except (ProviderError, TurnTimeoutError, RuntimeError):
                pass
            if time.monotonic() - started < PAUSE_SECONDS:
                done.wait(pause)
                pause = min(pause * 2, 120)  # do not spend the quota knocking on a full door

    askers = [Thread(target=ask, args=(wait,), name=f"asker-{n}", daemon=True) for n, wait in enumerate(starts)]
    for asker in askers:
        asker.start()
    done.wait(seconds)
    answered = done.is_set()
    done.set()  # the others stop by themselves
    for asker in askers:
        asker.join(10)
    return answered


def _row(item: ReviewedFinding) -> str:
    finding = item.finding
    return f"{item.number}. [{finding.tool}] {finding.file}, line {finding.line}: {finding.title[:260]}"


def join_same(items: list[ReviewedFinding], config_path: str) -> tuple[list[ReviewedFinding], bool]:
    """Put together the notes that tell the same problem. All the text of each tool is kept.

    The second value is False when a model did not answer, so it is worth trying again.
    """

    if len({i.finding.tool for i in items}) < 2:
        return items, True
    complete = True
    # Notes about the same file or page go side by side, so they fall in the same batch.
    near = sorted(items, key=lambda i: (i.finding.file.split("?")[0], i.finding.line, i.number))
    gone: set[int] = set()
    for start in range(0, len(near), MAX_LISTED):
        batch = near[start : start + MAX_LISTED]
        if len({i.finding.tool for i in batch}) < 2:
            continue
        groups = _ask_same(batch, config_path)
        if groups is None:
            complete = False
            break  # the next batch would wait for nothing
        for numbers, line in groups:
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
    return [i for i in items if i.number not in gone], complete


def _only_from(line: str, same: list[ReviewedFinding]) -> bool:
    """A name with a number in it (a version, a CVE, a path) must come from one of the tools."""

    said = " ".join(f"{i.finding.title} {i.finding.fix} {i.finding.file} {i.finding.line}" for i in same).lower()
    return bool(line) and all(word.strip(".,:;'\"`()").lower() in said for word in line.split() if re.search(r"\d", word))


Groups = list[tuple[set[int], str]]


class _Sheet:
    """One answer, and the checks it has to pass whichever way a model sends it."""

    def __init__(self, known: set[int]) -> None:
        self.known, self.groups, self.done, self._one = known, [], Event(), Lock()
        self.answered = False

    def check(self, groups: list[list[int]], lines: list[str]) -> str:
        used: set[int] = set()
        clean: Groups = []
        for place, numbers in enumerate(groups):
            wanted = set(numbers)
            if not wanted <= self.known or wanted & used:
                return "Rejected: use only numbers from the list, and each number once."
            used |= wanted
            if len(wanted) > 1:
                line = " ".join(lines[place].split()) if place < len(lines) else ""
                clean.append((wanted, line[:400]))
        with self._one:  # two askers may finish together, and only the first one counts
            if not self.done.is_set():
                self.groups, self.answered = clean, True
                self.done.set()
        return "Saved. Reply: done."

    def read(self, text: str) -> None:
        try:
            data = json.loads(text[text.find("{") : text.rfind("}") + 1])
            groups = [[int(n) for n in row] for row in data["groups"]]
            self.check(groups, [str(line) for line in data.get("lines", [])])
        except (ValueError, KeyError, TypeError, AttributeError):
            pass


_RULES = (
    "Read the notebook.\nDifferent tools looked at the same project and each wrote in its own words.\n"
    "Group the numbers that ask for the SAME change. Near topics are not the same problem.\n"
    "Some tools read the code and others visit the pages, so one problem can be seen from both sides.\n"
    "Use only groups of two or more. Leave out the notes that are alone.\n"
    "For each group write one line that has every detail of its notes and adds nothing new.\n"
    "Example: '1. Error in funds' and '2. Error in funds and payment' are the same, so "
    "groups [[1, 2]] and lines ['Error in funds and payment'].\n\n"
)


def _ask_same(group: list[ReviewedFinding], config_path: str) -> Groups | None:
    rows, known = "\n".join(map(_row, group)), {i.number for i in group}
    compared = _Sheet(known)
    other = Path(config_path).with_name(COMPARER)
    if other.is_file():
        _turn(
            "comparer", "You compare notes from different security tools. Answer only with JSON.",
            f'{_RULES}{rows}\n\nAnswer only with JSON, like this: {{"groups": [[1, 2]], "lines": ["..."]}}',
            [], compared.done, str(other), compared.read, COMPARE_SECONDS, COMPARE_STARTS,
        )
        if compared.answered:
            return _press(compared.groups, rows, known, config_path)
    # No comparer, or it never answered: the one with hands does both things.
    return _press(None, rows, known, config_path)


def _press(compared: Groups | None, rows: str, known: set[int], config_path: str) -> Groups | None:
    """The model with hands writes the groups in the list. What was compared is never lost."""

    if compared == []:
        return []
    sheet = _Sheet(known)

    @tool(min_scope="READ_ONLY", idempotent=True)
    def submit_groups(groups: list[list[int]], lines: list[str]) -> str:
        """Write in the list the groups of numbers that tell the same problem, and one line for each group."""

        return sheet.check(groups, lines)

    message = f"{_RULES}{rows}"
    if compared:
        draft = json.dumps({"groups": [sorted(n) for n, _ in compared], "lines": [line for _, line in compared]})
        message = (
            "Read the notebook.\nA colleague compared these notes and found the groups below. Take out a group only "
            f"if its notes are clearly different problems, and send the rest.\n\n{rows}\n\nGroups: {draft}"
        )
    _turn(
        "hands",
        f"You keep the list of a security report. Call the function submit_groups once. It is the only function.\n{_TASK}",
        message, [submit_groups], sheet.done, config_path, sheet.read, HANDS_SECONDS, HANDS_STARTS,
    )
    return sheet.groups if sheet.answered else compared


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
