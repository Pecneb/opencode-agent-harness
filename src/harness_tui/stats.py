"""Pure aggregation helpers that turn parsed harness data into dashboard figures.

The functions in this module never touch the filesystem and never import Rich.
They take already parsed :class:`~harness_tui.models.Task` and
:class:`~harness_tui.models.HarnessEvent` objects and return frozen dataclasses
that the dashboard renders as-is.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from harness_tui.models import FAILURE_EVENT_NAMES, HarnessEvent, Task

#: Status keys that always appear in :attr:`BacklogStats.status_counts`, in this order.
CANONICAL_STATUSES: tuple[str, ...] = ("todo", "in_progress", "done", "blocked")


@dataclass(frozen=True, slots=True)
class BacklogStats:
    """Aggregated figures of the harness task backlog."""

    total: int
    status_counts: dict[str, int]
    total_attempts: int
    active_task: Task | None
    blocked_task_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EventStats:
    """Aggregated figures of the harness event log."""

    events_total: int
    started: int
    completed: int
    failed: int
    failures_by_kind: dict[str, int]
    avg_duration_s: float | None
    last_events: tuple[HarnessEvent, ...]


@dataclass(frozen=True, slots=True)
class DashboardStats:
    """Combined figures rendered by the dashboard."""

    backlog: BacklogStats
    event: EventStats
    errors: tuple[str, ...]


def compute_backlog_stats(tasks: Sequence[Task]) -> BacklogStats:
    """Aggregate the task backlog.

    ``status_counts`` always starts with the canonical statuses
    (``todo``, ``in_progress``, ``done``, ``blocked``) set to zero; any other
    status is appended as an extra key the first time it is seen.  The active
    task is the first ``in_progress`` task in file order, blocked task ids keep
    file order and ``total_attempts`` sums the attempts of every task.
    """
    status_counts: dict[str, int] = dict.fromkeys(CANONICAL_STATUSES, 0)
    total_attempts = 0
    active_task: Task | None = None
    blocked_task_ids: list[str] = []

    for task in tasks:
        status_counts[task.status] = status_counts.get(task.status, 0) + 1
        total_attempts += task.attempts
        if task.status == "in_progress" and active_task is None:
            active_task = task
        if task.status == "blocked":
            blocked_task_ids.append(task.id)

    return BacklogStats(
        total=len(tasks),
        status_counts=status_counts,
        total_attempts=total_attempts,
        active_task=active_task,
        blocked_task_ids=tuple(blocked_task_ids),
    )


def compute_event_stats(events: Sequence[HarnessEvent], *, tail: int = 10) -> EventStats:
    """Aggregate the event log.

    Counts ``task_started`` and ``task_completed`` events, groups the events
    named in :data:`~harness_tui.models.FAILURE_EVENT_NAMES` by kind (only
    kinds that actually occurred, in sorted order) and averages the duration
    of every event that carries one.  ``last_events`` holds the last
    ``min(tail, len(events))`` events in file order; a negative ``tail`` raises
    ``ValueError``.
    """
    if tail < 0:
        raise ValueError(f"tail must not be negative, got {tail}")

    started = 0
    completed = 0
    failure_counts: dict[str, int] = {}
    durations: list[float] = []

    for event in events:
        if event.event == "task_started":
            started += 1
        elif event.event == "task_completed":
            completed += 1
        if event.event in FAILURE_EVENT_NAMES:
            failure_counts[event.event] = failure_counts.get(event.event, 0) + 1
        if event.duration_s is not None:
            durations.append(event.duration_s)

    failures_by_kind = {kind: failure_counts[kind] for kind in sorted(failure_counts)}
    avg_duration_s = round(statistics.fmean(durations), 3) if durations else None
    # ``events[-tail:]`` keeps at most ``tail`` trailing items and still yields
    # the whole log when ``tail`` exceeds its length.
    last_events = tuple(events[-tail:]) if tail else ()

    return EventStats(
        events_total=len(events),
        started=started,
        completed=completed,
        failed=sum(failures_by_kind.values()),
        failures_by_kind=failures_by_kind,
        avg_duration_s=avg_duration_s,
        last_events=last_events,
    )


def compute_dashboard_stats(
    tasks: Sequence[Task],
    events: Sequence[HarnessEvent],
    errors: Sequence[str] = (),
) -> DashboardStats:
    """Combine backlog and event figures with the loader diagnostics."""
    return DashboardStats(
        backlog=compute_backlog_stats(tasks),
        event=compute_event_stats(events),
        errors=tuple(errors),
    )
