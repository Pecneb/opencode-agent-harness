"""Tolerant, read-only loaders for the harness backlog and event log.

This is the only module that touches the filesystem for the dashboard.  Every
loader is defensive: a missing, half-written or otherwise damaged file must
never crash the TUI, it only produces a short diagnostic message that the
dashboard can display next to the data.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from harness_tui.models import HarnessEvent, Task


def load_tasks(path: Path) -> tuple[list[Task], str | None]:
    """Load the task backlog from ``path``.

    Returns the tasks in file order together with an optional diagnostic.
    A missing file yields ``([], "tasks file not found: <path>")``; an
    unreadable file, invalid JSON or a payload without a ``tasks`` list yields
    ``([], "<diagnostic>")``.  Entries that cannot be parsed are skipped and
    reported as ``"skipped N invalid task entries"``.  The diagnostic is
    ``None`` when everything could be read.
    """
    try:
        raw_text: str = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], f"tasks file not found: {path}"
    except (OSError, ValueError, AttributeError) as exc:
        return [], f"tasks file unreadable: {exc}"

    try:
        payload: Any = json.loads(raw_text)
    except ValueError as exc:
        return [], f"invalid tasks JSON: {exc}"

    if not isinstance(payload, dict):
        return [], "invalid tasks payload: expected a JSON object"
    raw_tasks: Any = payload.get("tasks")
    if not isinstance(raw_tasks, list):
        return [], "invalid tasks payload: 'tasks' must be a list"

    tasks: list[Task] = []
    skipped: int = 0
    for entry in raw_tasks:
        try:
            tasks.append(Task.from_dict(entry))
        except (KeyError, TypeError, ValueError, AttributeError):
            skipped += 1

    diagnostic: str | None = None
    if skipped:
        diagnostic = f"skipped {skipped} invalid task entries"
    return tasks, diagnostic


def load_events(path: Path) -> tuple[list[HarnessEvent], str | None]:
    """Load the JSONL event log from ``path``.

    Returns the events in file order together with an optional diagnostic.
    A missing event log is normal (the loop did not run yet) and yields
    ``([], None)``; the same holds for an unreadable file.  Blank lines are
    ignored and malformed lines (bad JSON, wrong types or a torn last line)
    are skipped and reported as ``"skipped N malformed event lines"``.  The
    diagnostic is ``None`` when every line could be parsed.
    """
    try:
        raw_text: str = path.read_text(encoding="utf-8")
    except (OSError, ValueError, AttributeError):
        return [], None

    events: list[HarnessEvent] = []
    skipped: int = 0
    for line in raw_text.splitlines():
        if not line.strip():
            continue
        try:
            payload: Any = json.loads(line)
            events.append(HarnessEvent.from_dict(payload))
        except (KeyError, TypeError, ValueError, AttributeError):
            skipped += 1

    diagnostic: str | None = None
    if skipped:
        diagnostic = f"skipped {skipped} malformed event lines"
    return events, diagnostic
