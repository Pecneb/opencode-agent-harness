"""Typed, read-only data models for the harness TUI dashboard.

The dataclasses in this module mirror the on-disk contracts written by
``harness/loop.py``: the ``harness/tasks.json`` backlog and the
``harness/events.jsonl`` event log.  Every model is frozen so the dashboard can
treat a parsed snapshot as immutable state.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: Names of the events that report a failed attempt.  Failure event names end with "_failed".
FAILURE_EVENT_NAMES: frozenset[str] = frozenset({"gate_failed", "review_failed", "task_failed"})


@dataclass(frozen=True, slots=True)
class Task:
    """Single unit of work of the harness backlog, as shown by the dashboard."""

    id: str
    title: str
    status: str = "todo"
    attempts: int = 0
    depends_on: tuple[str, ...] = ()
    replanned: bool = False
    last_error: str | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Task:
        """Build a task from a raw mapping, ignoring unknown keys.

        ``id`` and ``title`` are mandatory and must be strings; a missing key
        raises ``KeyError`` and a non-string value raises ``TypeError``.  The
        remaining fields are coerced to their declared types and fall back to
        their defaults when absent or ``None``.
        """
        task_id: Any = raw["id"]
        title: Any = raw["title"]
        if not isinstance(task_id, str):
            raise TypeError(f"task id must be a string, got {type(task_id).__name__}")
        if not isinstance(title, str):
            raise TypeError(f"task title must be a string, got {type(title).__name__}")

        status: Any = raw.get("status")
        attempts: Any = raw.get("attempts")
        replanned: Any = raw.get("replanned")
        last_error: Any = raw.get("last_error")
        raw_depends_on: Any = raw.get("depends_on")

        depends_on: tuple[str, ...] = ()
        if raw_depends_on is not None:
            if not isinstance(raw_depends_on, (list, tuple)):
                raise ValueError(
                    f"depends_on must be a list of task ids, got {type(raw_depends_on).__name__}"
                )
            depends_on = tuple(str(dep) for dep in raw_depends_on)

        return cls(
            id=task_id,
            title=title,
            status="todo" if status is None else str(status),
            attempts=0 if attempts is None else int(attempts),
            depends_on=depends_on,
            replanned=False if replanned is None else bool(replanned),
            last_error=None if last_error is None else str(last_error),
        )


@dataclass(frozen=True, slots=True)
class HarnessEvent:
    """Single structured record of the JSONL harness event log."""

    event: str
    ts: float
    task: str | None = None
    attempt: int | None = None
    duration_s: float | None = None
    detail: str | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> HarnessEvent:
        """Build an event from a raw mapping.

        ``event`` must be a non-empty string and ``ts`` a number (``bool`` is
        rejected); a missing key raises ``KeyError`` and a wrong type raises
        ``TypeError`` or ``ValueError``.  The optional keys default to ``None``
        and are coerced to their declared types when present.
        """
        event: Any = raw["event"]
        ts: Any = raw["ts"]
        if not isinstance(event, str):
            raise TypeError(f"event name must be a string, got {type(event).__name__}")
        if not event:
            raise ValueError("event name must not be empty")
        if isinstance(ts, bool) or not isinstance(ts, (int, float)):
            raise TypeError(f"event ts must be a number, got {type(ts).__name__}")

        task: Any = raw.get("task")
        attempt: Any = raw.get("attempt")
        duration_s: Any = raw.get("duration_s")
        detail: Any = raw.get("detail")

        return cls(
            event=event,
            ts=float(ts),
            task=None if task is None else str(task),
            attempt=None if attempt is None else int(attempt),
            duration_s=None if duration_s is None else float(duration_s),
            detail=None if detail is None else str(detail),
        )
