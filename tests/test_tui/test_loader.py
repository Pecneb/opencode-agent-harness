"""Tests for the tolerant harness backlog and event log loaders."""

from __future__ import annotations

import json
from pathlib import Path
from types import ModuleType

from harness_tui.loader import load_events, load_tasks
from harness_tui.models import HarnessEvent, Task


def write_tasks_file(path: Path, payload: object) -> Path:
    """Write ``payload`` as JSON to ``path`` and return the path."""
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def write_events_file(path: Path, lines: list[str]) -> Path:
    """Write ``lines`` as a JSONL event log to ``path`` and return the path."""
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_load_tasks_reads_empty_backlog(tmp_path: Path) -> None:
    tasks_file = write_tasks_file(tmp_path / "tasks.json", {"tasks": []})

    tasks, diagnostic = load_tasks(tasks_file)

    assert tasks == []
    assert diagnostic is None


def test_load_tasks_reads_full_record(tmp_path: Path) -> None:
    tasks_file = write_tasks_file(
        tmp_path / "tasks.json",
        {
            "tasks": [
                {
                    "id": "T-002",
                    "title": "Add data models",
                    "status": "in_progress",
                    "attempts": 2,
                    "depends_on": ["T-001"],
                    "replanned": True,
                    "last_error": "ruff check failed",
                }
            ]
        },
    )

    tasks, diagnostic = load_tasks(tasks_file)

    assert diagnostic is None
    assert tasks == [
        Task(
            id="T-002",
            title="Add data models",
            status="in_progress",
            attempts=2,
            depends_on=("T-001",),
            replanned=True,
            last_error="ruff check failed",
        )
    ]


def test_load_tasks_ignores_unknown_keys(tmp_path: Path) -> None:
    tasks_file = write_tasks_file(
        tmp_path / "tasks.json",
        {
            "tasks": [
                {
                    "id": "T-001",
                    "title": "First task",
                    "spec": "do the thing",
                    "files_owned": ["src/app.py"],
                    "verify": "pytest -q",
                }
            ]
        },
    )

    tasks, diagnostic = load_tasks(tasks_file)

    assert diagnostic is None
    assert tasks == [Task(id="T-001", title="First task")]


def test_load_tasks_reports_missing_file(tmp_path: Path) -> None:
    missing = tmp_path / "tasks.json"

    tasks, diagnostic = load_tasks(missing)

    assert tasks == []
    assert diagnostic == f"tasks file not found: {missing}"


def test_load_tasks_reports_invalid_json(tmp_path: Path) -> None:
    tasks_file = tmp_path / "tasks.json"
    tasks_file.write_text("{not json", encoding="utf-8")

    tasks, diagnostic = load_tasks(tasks_file)

    assert tasks == []
    assert diagnostic is not None
    assert diagnostic != ""


def test_load_tasks_reports_top_level_list(tmp_path: Path) -> None:
    tasks_file = write_tasks_file(tmp_path / "tasks.json", [{"id": "T-001"}])

    tasks, diagnostic = load_tasks(tasks_file)

    assert tasks == []
    assert diagnostic is not None
    assert diagnostic != ""


def test_load_tasks_skips_entries_without_id(tmp_path: Path) -> None:
    tasks_file = write_tasks_file(
        tmp_path / "tasks.json",
        {
            "tasks": [
                {"title": "No id here"},
                {"id": "T-002", "title": "Valid task"},
            ]
        },
    )

    tasks, diagnostic = load_tasks(tasks_file)

    assert [task.id for task in tasks] == ["T-002"]
    assert diagnostic == "skipped 1 invalid task entries"


def test_load_tasks_preserves_file_order(tmp_path: Path) -> None:
    tasks_file = write_tasks_file(
        tmp_path / "tasks.json",
        {
            "tasks": [
                {"id": "T-003", "title": "Third"},
                {"id": "T-001", "title": "First"},
                {"id": "T-002", "title": "Second"},
            ]
        },
    )

    tasks, diagnostic = load_tasks(tasks_file)

    assert diagnostic is None
    assert [task.id for task in tasks] == ["T-003", "T-001", "T-002"]


def test_load_events_without_log_returns_no_diagnostic(tmp_path: Path) -> None:
    events, diagnostic = load_events(tmp_path / "events.jsonl")

    assert events == []
    assert diagnostic is None


def test_load_events_reads_all_fields_in_order(tmp_path: Path) -> None:
    events_file = write_events_file(
        tmp_path / "events.jsonl",
        [
            json.dumps(
                {
                    "event": "task_started",
                    "ts": 1.5,
                    "task": "T-001",
                    "attempt": 1,
                    "duration_s": 0.25,
                    "detail": "starting",
                }
            ),
            json.dumps({"event": "task_completed", "ts": 2.5, "task": "T-001", "attempt": 1}),
        ],
    )

    events, diagnostic = load_events(events_file)

    assert diagnostic is None
    assert events == [
        HarnessEvent(
            event="task_started",
            ts=1.5,
            task="T-001",
            attempt=1,
            duration_s=0.25,
            detail="starting",
        ),
        HarnessEvent(event="task_completed", ts=2.5, task="T-001", attempt=1),
    ]


def test_load_events_ignores_blank_lines(tmp_path: Path) -> None:
    events_file = write_events_file(
        tmp_path / "events.jsonl",
        [
            json.dumps({"event": "task_started", "ts": 1.0}),
            "",
            "   ",
            json.dumps({"event": "task_completed", "ts": 2.0}),
        ],
    )

    events, diagnostic = load_events(events_file)

    assert diagnostic is None
    assert [event.event for event in events] == ["task_started", "task_completed"]


def test_load_events_skips_malformed_lines(tmp_path: Path) -> None:
    events_file = write_events_file(
        tmp_path / "events.jsonl",
        [
            json.dumps({"event": "task_started", "ts": 1.0}),
            "{not json",
            json.dumps({"ts": 2.0}),
            json.dumps({"event": "task_failed", "ts": "not-a-number"}),
            '{"event": "task_completed", "ts": 3.0',
        ],
    )

    events, diagnostic = load_events(events_file)

    assert [event.event for event in events] == ["task_started"]
    assert diagnostic == "skipped 4 malformed event lines"


def test_load_events_round_trips_harness_events(harness_loop: ModuleType, tmp_path: Path) -> None:
    events_file = tmp_path / "events.jsonl"
    written = [
        harness_loop.HarnessEvent(
            event="gate_failed",
            ts=1.25,
            task="T-002",
            attempt=2,
            duration_s=3.5,
            detail="ruff check failed",
        ),
        harness_loop.HarnessEvent(event="loop_completed", ts=4.75),
    ]
    for event in written:
        harness_loop.append_event(events_file, event)

    events, diagnostic = load_events(events_file)

    assert diagnostic is None
    assert events == [
        HarnessEvent(
            event=event.event,
            ts=event.ts,
            task=event.task,
            attempt=event.attempt,
            duration_s=event.duration_s,
            detail=event.detail,
        )
        for event in written
    ]
