"""Tests for the pure dashboard aggregation helpers."""

from __future__ import annotations

import pytest

from harness_tui.models import HarnessEvent, Task
from harness_tui.stats import (
    compute_backlog_stats,
    compute_dashboard_stats,
    compute_event_stats,
)


def make_task(
    task_id: str,
    status: str = "todo",
    attempts: int = 0,
) -> Task:
    """Build a task with the given id, status and attempt count."""
    return Task(id=task_id, title=f"Task {task_id}", status=status, attempts=attempts)


def make_event(
    name: str,
    ts: float = 0.0,
    duration_s: float | None = None,
) -> HarnessEvent:
    """Build an event with the given name, timestamp and duration."""
    return HarnessEvent(event=name, ts=ts, duration_s=duration_s)


def test_backlog_stats_for_empty_backlog() -> None:
    stats = compute_backlog_stats([])

    assert stats.total == 0
    assert stats.status_counts == {"todo": 0, "in_progress": 0, "done": 0, "blocked": 0}
    assert stats.total_attempts == 0
    assert stats.active_task is None
    assert stats.blocked_task_ids == ()


def test_backlog_stats_counts_mixed_statuses_and_unknown_status() -> None:
    tasks = [
        make_task("T-001", "todo"),
        make_task("T-002", "in_progress", attempts=2),
        make_task("T-003", "done", attempts=1),
        make_task("T-004", "blocked"),
        make_task("T-005", "paused"),
        make_task("T-006", "paused"),
    ]

    stats = compute_backlog_stats(tasks)

    assert stats.total == len(tasks)
    assert sum(stats.status_counts.values()) == stats.total
    assert stats.status_counts == {
        "todo": 1,
        "in_progress": 1,
        "done": 1,
        "blocked": 1,
        "paused": 2,
    }


def test_backlog_stats_keeps_canonical_status_order_and_appends_extras() -> None:
    tasks = [make_task("T-001", "paused"), make_task("T-002", "todo")]

    stats = compute_backlog_stats(tasks)

    assert list(stats.status_counts) == ["todo", "in_progress", "done", "blocked", "paused"]


def test_backlog_stats_reports_active_task_blocked_ids_and_attempts() -> None:
    first_active = make_task("T-002", "in_progress", attempts=2)
    tasks = [
        make_task("T-001", "todo", attempts=1),
        first_active,
        make_task("T-003", "in_progress", attempts=3),
        make_task("T-004", "blocked", attempts=1),
        make_task("T-005", "blocked"),
    ]

    stats = compute_backlog_stats(tasks)

    assert stats.active_task == first_active
    assert stats.blocked_task_ids == ("T-004", "T-005")
    assert stats.total_attempts == 7


def test_backlog_stats_has_no_active_task_without_in_progress() -> None:
    stats = compute_backlog_stats([make_task("T-001", "todo"), make_task("T-002", "done")])

    assert stats.active_task is None


def test_event_stats_for_empty_log() -> None:
    stats = compute_event_stats([])

    assert stats.events_total == 0
    assert stats.started == 0
    assert stats.completed == 0
    assert stats.failed == 0
    assert stats.failures_by_kind == {}
    assert stats.avg_duration_s is None
    assert stats.last_events == ()


def test_event_stats_counts_failures_by_kind_with_sorted_keys() -> None:
    events = [
        make_event("task_started", ts=1.0),
        make_event("task_started", ts=2.0),
        make_event("task_completed", ts=3.0),
        make_event("gate_failed", ts=4.0),
        make_event("task_failed", ts=5.0),
        make_event("gate_failed", ts=6.0),
        make_event("review_failed", ts=7.0),
        make_event("loop_completed", ts=8.0),
    ]

    stats = compute_event_stats(events)

    assert stats.events_total == len(events)
    assert stats.started == 2
    assert stats.completed == 1
    assert stats.failed == 4
    assert stats.failures_by_kind == {"gate_failed": 2, "review_failed": 1, "task_failed": 1}
    assert list(stats.failures_by_kind) == ["gate_failed", "review_failed", "task_failed"]
    assert stats.failed == sum(stats.failures_by_kind.values())


def test_event_stats_averages_only_events_with_duration() -> None:
    events = [
        make_event("task_started", ts=1.0, duration_s=1.0),
        make_event("task_completed", ts=2.0, duration_s=2.0),
        make_event("task_failed", ts=3.0, duration_s=6.0),
        make_event("loop_completed", ts=4.0),
    ]

    stats = compute_event_stats(events)

    assert stats.avg_duration_s == pytest.approx(3.0)


def test_event_stats_average_is_none_without_durations() -> None:
    events = [make_event("task_started", ts=1.0), make_event("task_completed", ts=2.0)]

    stats = compute_event_stats(events)

    assert stats.avg_duration_s is None


def test_event_stats_average_is_rounded_to_three_decimals() -> None:
    events = [
        make_event("task_completed", ts=1.0, duration_s=1.0),
        make_event("task_completed", ts=2.0, duration_s=1.0),
        make_event("task_completed", ts=3.0, duration_s=2.0),
    ]

    stats = compute_event_stats(events)

    assert stats.avg_duration_s == pytest.approx(1.333)


def test_event_stats_keeps_last_events_in_file_order_with_default_tail() -> None:
    events = [make_event(f"event_{index}", ts=float(index)) for index in range(12)]

    stats = compute_event_stats(events)

    assert len(stats.last_events) == 10
    assert [event.event for event in stats.last_events] == [
        f"event_{index}" for index in range(2, 12)
    ]


def test_event_stats_last_events_with_custom_tail() -> None:
    events = [make_event(f"event_{index}", ts=float(index)) for index in range(5)]

    stats = compute_event_stats(events, tail=2)

    assert [event.event for event in stats.last_events] == ["event_3", "event_4"]


def test_event_stats_last_events_with_tail_larger_than_log() -> None:
    events = [make_event(f"event_{index}", ts=float(index)) for index in range(3)]

    stats = compute_event_stats(events, tail=50)

    assert len(stats.last_events) == 3
    assert [event.event for event in stats.last_events] == ["event_0", "event_1", "event_2"]


def test_event_stats_last_events_with_tail_just_above_log_length() -> None:
    events = [make_event(f"event_{index}", ts=float(index)) for index in range(3)]

    stats = compute_event_stats(events, tail=5)

    assert len(stats.last_events) == 3
    assert [event.event for event in stats.last_events] == ["event_0", "event_1", "event_2"]


def test_event_stats_last_events_with_zero_tail() -> None:
    events = [make_event("task_started", ts=1.0)]

    stats = compute_event_stats(events, tail=0)

    assert stats.last_events == ()


def test_event_stats_rejects_negative_tail() -> None:
    with pytest.raises(ValueError):
        compute_event_stats([make_event("task_started", ts=1.0)], tail=-1)


def test_dashboard_stats_carries_loader_errors() -> None:
    tasks = [make_task("T-001", "todo")]
    events = [make_event("task_started", ts=1.0)]

    stats = compute_dashboard_stats(tasks, events, ["tasks file not found: /tmp/tasks.json"])

    assert stats.errors == ("tasks file not found: /tmp/tasks.json",)
    assert stats.backlog == compute_backlog_stats(tasks)
    assert stats.event == compute_event_stats(events)


def test_dashboard_stats_without_errors() -> None:
    stats = compute_dashboard_stats([], [])

    assert stats.errors == ()
    assert stats.backlog.total == 0
    assert stats.event.events_total == 0
