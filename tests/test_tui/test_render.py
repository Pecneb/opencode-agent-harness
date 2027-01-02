"""Tests for the Rich rendering of the dashboard snapshot."""

from __future__ import annotations

import io
from datetime import datetime

from rich.console import Console

from harness_tui.models import HarnessEvent, Task
from harness_tui.render import render_dashboard
from harness_tui.stats import DashboardStats, compute_dashboard_stats

CONSOLE_WIDTH = 120


def render(stats: DashboardStats) -> str:
    """Render the dashboard snapshot into plain text."""
    buffer = io.StringIO()
    console = Console(file=buffer, width=CONSOLE_WIDTH, legacy_windows=False)
    console.print(render_dashboard(stats))
    return buffer.getvalue()


def make_task(
    task_id: str,
    title: str = "A task",
    status: str = "todo",
    attempts: int = 0,
    last_error: str | None = None,
) -> Task:
    """Build a task with the given id, title, status and attempt count."""
    return Task(
        id=task_id,
        title=title,
        status=status,
        attempts=attempts,
        last_error=last_error,
    )


def make_event(
    name: str,
    ts: float = 0.0,
    task: str | None = None,
    attempt: int | None = None,
    duration_s: float | None = None,
    detail: str | None = None,
) -> HarnessEvent:
    """Build an event with the given name, timestamp and payload."""
    return HarnessEvent(
        event=name,
        ts=ts,
        task=task,
        attempt=attempt,
        duration_s=duration_s,
        detail=detail,
    )


def data_row(output: str, header: str) -> list[str]:
    """Return the cells of the first data row below the given table header."""
    lines = output.splitlines()
    index = next(i for i, line in enumerate(lines) if header in line)
    for line in lines[index + 1 :]:
        if line.strip() and "─" not in line:
            return line.replace("│", " ").split()
    raise AssertionError(f"no data row found below the {header!r} header")


def test_render_dashboard_shows_every_panel_title() -> None:
    stats = compute_dashboard_stats([], [])

    output = render(stats)

    assert "Backlog" in output
    assert "Active task" in output
    assert "Attempts" in output
    assert "Last events" in output


def test_backlog_panel_shows_total_and_every_status_count() -> None:
    tasks = [
        make_task("T-001", status="todo"),
        make_task("T-002", status="in_progress", attempts=2),
        make_task("T-003", status="done", attempts=1),
        make_task("T-004", status="blocked"),
    ]

    output = render(compute_dashboard_stats(tasks, []))

    assert "Total" in output
    for status in ("todo", "in_progress", "done", "blocked"):
        assert status in output
    assert data_row(output, "Total") == ["4", "1", "1", "1", "1"]


def test_backlog_panel_shows_unknown_status_column() -> None:
    tasks = [
        make_task("T-001", status="todo"),
        make_task("T-002", status="paused"),
        make_task("T-003", status="paused"),
    ]

    output = render(compute_dashboard_stats(tasks, []))

    assert "paused" in output
    header = next(line for line in output.splitlines() if "Total" in line)
    assert header.index("todo") < header.index("paused")
    assert header.index("blocked") < header.index("paused")
    assert data_row(output, "Total") == ["3", "1", "0", "0", "0", "2"]


def test_active_task_panel_shows_idle_without_active_task() -> None:
    stats = compute_dashboard_stats([make_task("T-001")], [])

    output = render(stats)

    assert "idle" in output


def test_active_task_panel_shows_id_title_and_attempt() -> None:
    tasks = [make_task("T-002", title="Render the dashboard", status="in_progress", attempts=3)]

    output = render(compute_dashboard_stats(tasks, []))

    assert "T-002 - Render the dashboard" in output
    assert "attempt 3" in output
    assert "idle" not in output


def test_active_task_panel_truncates_long_last_error() -> None:
    tasks = [
        make_task(
            "T-002",
            title="Render the dashboard",
            status="in_progress",
            attempts=1,
            last_error="e" * 120,
        )
    ]

    output = render(compute_dashboard_stats(tasks, []))

    assert "e" * 80 in output
    assert "e" * 81 not in output


def test_active_task_panel_lists_blocked_task_ids() -> None:
    tasks = [
        make_task("T-002", status="in_progress"),
        make_task("T-004", status="blocked"),
        make_task("T-005", status="blocked"),
    ]

    output = render(compute_dashboard_stats(tasks, []))

    assert "Blocked: T-004, T-005" in output


def test_attempts_panel_shows_attempt_figures() -> None:
    tasks = [make_task("T-001", status="done", attempts=2), make_task("T-002", attempts=1)]
    events = [
        make_event("task_started", ts=1.0),
        make_event("task_started", ts=2.0),
        make_event("task_completed", ts=3.0, duration_s=1.0),
        make_event("task_completed", ts=4.0, duration_s=3.0),
    ]

    output = render(compute_dashboard_stats(tasks, events))

    assert "Attempts" in output
    assert "Started" in output
    assert "Completed" in output
    assert "Failures" in output
    assert "Avg duration" in output
    assert data_row(output, "Avg duration") == ["3", "2", "2", "0", "2.000s"]


def test_attempts_panel_shows_failure_breakdown() -> None:
    events = [
        make_event("gate_failed", ts=1.0),
        make_event("review_failed", ts=2.0),
        make_event("gate_failed", ts=3.0),
    ]

    output = render(compute_dashboard_stats([], events))

    assert "3 (gate_failed=2, review_failed=1)" in output


def test_attempts_panel_shows_average_duration() -> None:
    events = [make_event("task_completed", ts=1.0, duration_s=1.0)]

    output = render(compute_dashboard_stats([], events))

    assert "1.000s" in output
    assert "n/a" not in output


def test_attempts_panel_shows_not_available_without_durations() -> None:
    events = [make_event("task_started", ts=1.0)]

    output = render(compute_dashboard_stats([], events))

    assert "n/a" in output


def test_events_panel_shows_columns_and_rows() -> None:
    events = [
        make_event(
            "task_completed",
            ts=1700000000.0,
            task="T-001",
            attempt=2,
            duration_s=1.5,
            detail="ok",
        )
    ]

    output = render(compute_dashboard_stats([], events))

    for column in ("Time", "Event", "Task", "Attempt", "Duration", "Detail"):
        assert column in output
    expected_time = datetime.fromtimestamp(1700000000.0).strftime("%H:%M:%S")
    assert data_row(output, "Detail") == [
        expected_time,
        "task_completed",
        "T-001",
        "2",
        "1.5s",
        "ok",
    ]


def test_events_panel_formats_time_as_local_clock_time() -> None:
    events = [make_event("task_started", ts=1700000000.0)]

    output = render(compute_dashboard_stats([], events))

    expected = datetime.fromtimestamp(1700000000.0).strftime("%H:%M:%S")
    assert expected in output


def test_events_panel_uses_placeholders_for_missing_values() -> None:
    events = [make_event("loop_completed", ts=1700000000.0)]

    output = render(compute_dashboard_stats([], events))

    row = next(line for line in output.splitlines() if "loop_completed" in line)
    assert row.count("-") == 4


def test_events_panel_truncates_long_detail() -> None:
    events = [make_event("task_started", ts=1700000000.0, detail="d" * 100)]

    output = render(compute_dashboard_stats([], events))

    assert "d" * 60 in output
    assert "d" * 61 not in output


def test_events_panel_shows_at_most_ten_rows() -> None:
    events = [make_event("task_completed", ts=float(index)) for index in range(12)]

    output = render(compute_dashboard_stats([], events))

    assert output.count("task_completed") == 10


def test_events_panel_shows_no_events_yet_when_empty() -> None:
    output = render(compute_dashboard_stats([], []))

    assert "no events yet" in output


def test_warnings_are_rendered_for_loader_errors() -> None:
    stats = compute_dashboard_stats([], [], ["tasks file not found: /tmp/tasks.json"])

    output = render(stats)

    assert "warning: tasks file not found: /tmp/tasks.json" in output


def test_render_dashboard_is_deterministic() -> None:
    stats = compute_dashboard_stats(
        [make_task("T-001", status="in_progress", attempts=1)],
        [make_event("task_started", ts=1700000000.0, task="T-001", attempt=1)],
        ["boom"],
    )

    assert render(stats) == render(stats)


def test_render_dashboard_does_not_mutate_the_snapshot() -> None:
    tasks = [make_task("T-001", status="in_progress", attempts=1)]
    events = [make_event("task_started", ts=1700000000.0, task="T-001", attempt=1)]
    stats = compute_dashboard_stats(tasks, events, ["boom"])
    before = (
        stats.backlog.status_counts.copy(),
        stats.event.failures_by_kind.copy(),
        stats.errors,
    )

    render(stats)

    assert stats.backlog.status_counts == before[0]
    assert stats.event.failures_by_kind == before[1]
    assert stats.errors == before[2]
