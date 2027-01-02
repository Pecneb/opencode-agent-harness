"""Tests for the dashboard application and its command-line entry point."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from rich.console import Console

from harness_tui import app
from harness_tui.__main__ import main

CONSOLE_WIDTH = 120


def write_tasks_file(path: Path) -> Path:
    """Write a small backlog with one active and one blocked task."""
    payload = {
        "tasks": [
            {
                "id": "T-001",
                "title": "Add the dashboard",
                "status": "in_progress",
                "attempts": 1,
            },
            {
                "id": "T-002",
                "title": "Document the dashboard",
                "status": "blocked",
                "attempts": 2,
            },
        ]
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def write_events_file(path: Path) -> Path:
    """Write a small JSONL event log."""
    lines = [
        json.dumps({"event": "task_started", "ts": 1700000000.0, "task": "T-001", "attempt": 1}),
        json.dumps({"event": "task_completed", "ts": 1700000001.0, "task": "T-001"}),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_build_dashboard_with_missing_files_renders_without_raising(tmp_path: Path) -> None:
    missing_tasks = tmp_path / "tasks.json"
    missing_events = tmp_path / "events.jsonl"

    renderable = app.build_dashboard(missing_tasks, missing_events)

    buffer = io.StringIO()
    Console(file=buffer, width=CONSOLE_WIDTH).print(renderable)
    output = buffer.getvalue()
    assert "no events yet" in output
    assert "idle" in output


def test_build_dashboard_reports_missing_files_as_warnings(tmp_path: Path) -> None:
    missing_tasks = tmp_path / "tasks.json"

    renderable = app.build_dashboard(missing_tasks, tmp_path / "events.jsonl")

    buffer = io.StringIO()
    Console(file=buffer, width=CONSOLE_WIDTH).print(renderable)
    output = buffer.getvalue()
    assert "tasks file not found:" in output
    assert missing_tasks.name in output


def test_build_dashboard_renders_the_fixture(tmp_path: Path) -> None:
    tasks_file = write_tasks_file(tmp_path / "tasks.json")
    events_file = write_events_file(tmp_path / "events.jsonl")

    renderable = app.build_dashboard(tasks_file, events_file)

    buffer = io.StringIO()
    Console(file=buffer, width=CONSOLE_WIDTH).print(renderable)
    output = buffer.getvalue()
    assert "T-001 - Add the dashboard" in output
    assert "task_completed" in output


def test_run_dashboard_once_prints_every_panel(tmp_path: Path) -> None:
    tasks_file = write_tasks_file(tmp_path / "tasks.json")
    events_file = write_events_file(tmp_path / "events.jsonl")
    buffer = io.StringIO()
    console = Console(file=buffer, width=CONSOLE_WIDTH)

    exit_code = app.run_dashboard(tasks_file, events_file, once=True, console=console)

    output = buffer.getvalue()
    assert exit_code == 0
    assert "Backlog" in output
    assert "Active task" in output
    assert "Attempts" in output
    assert "Last events" in output


def test_run_dashboard_live_path_refreshes_a_bounded_number_of_times(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tasks_file = write_tasks_file(tmp_path / "tasks.json")
    events_file = write_events_file(tmp_path / "events.jsonl")
    calls: list[int] = []
    original = app.build_dashboard

    def counting_build_dashboard(tasks: Path, events: Path) -> object:
        calls.append(1)
        return original(tasks, events)

    monkeypatch.setattr(app, "build_dashboard", counting_build_dashboard)
    buffer = io.StringIO()
    console = Console(file=buffer, width=CONSOLE_WIDTH)

    exit_code = app.run_dashboard(
        tasks_file,
        events_file,
        refresh_per_second=100.0,
        console=console,
        max_refreshes=3,
    )

    # Live builds one renderable on construction and one more when it stops,
    # so the refresh budget bounds the number of builds from above.
    assert exit_code == 0
    assert 3 <= len(calls) <= 5


def test_run_dashboard_live_path_re_reads_the_files_on_every_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tasks_file = write_tasks_file(tmp_path / "tasks.json")
    events_file = write_events_file(tmp_path / "events.jsonl")
    original = app.build_dashboard
    calls: list[int] = []

    def counting_build_dashboard(tasks: Path, events: Path) -> object:
        calls.append(1)
        return original(tasks, events)

    monkeypatch.setattr(app, "build_dashboard", counting_build_dashboard)
    buffer = io.StringIO()
    console = Console(file=buffer, width=CONSOLE_WIDTH)

    app.run_dashboard(
        tasks_file,
        events_file,
        refresh_per_second=100.0,
        console=console,
        max_refreshes=2,
    )

    # Every refresh goes through build_dashboard, so the files are re-read.
    assert len(calls) >= 2


def test_run_dashboard_live_path_shows_changes_made_between_refreshes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tasks_file = write_tasks_file(tmp_path / "tasks.json")
    events_file = write_events_file(tmp_path / "events.jsonl")
    original = app.build_dashboard
    calls: list[int] = []

    def rewriting_build_dashboard(tasks: Path, events: Path) -> object:
        calls.append(1)
        if len(calls) == 2:
            # The dashboard only shows the title of the active task, so the
            # replacement task has to be in_progress to become visible.
            tasks.write_text(
                json.dumps(
                    {
                        "tasks": [
                            {"id": "T-009", "title": "Rewritten title", "status": "in_progress"}
                        ]
                    }
                ),
                encoding="utf-8",
            )
        return original(tasks, events)

    monkeypatch.setattr(app, "build_dashboard", rewriting_build_dashboard)
    buffer = io.StringIO()
    console = Console(file=buffer, width=CONSOLE_WIDTH)

    app.run_dashboard(
        tasks_file,
        events_file,
        refresh_per_second=100.0,
        console=console,
        max_refreshes=3,
    )

    # The snapshot is built from the changed file, so the new title shows up.
    output = buffer.getvalue()
    assert "Rewritten title" in output
    assert "Add the dashboard" not in output


def test_run_dashboard_live_path_returns_zero_on_keyboard_interrupt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tasks_file = write_tasks_file(tmp_path / "tasks.json")
    events_file = write_events_file(tmp_path / "events.jsonl")
    original = app.build_dashboard
    calls: list[int] = []

    def interrupting_build_dashboard(tasks: Path, events: Path) -> object:
        calls.append(1)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return original(tasks, events)

    monkeypatch.setattr(app, "build_dashboard", interrupting_build_dashboard)
    buffer = io.StringIO()
    console = Console(file=buffer, width=CONSOLE_WIDTH)

    exit_code = app.run_dashboard(
        tasks_file,
        events_file,
        refresh_per_second=100.0,
        console=console,
        max_refreshes=10,
    )

    assert exit_code == 0


def test_run_dashboard_live_path_ends_on_a_non_terminal_console(tmp_path: Path) -> None:
    tasks_file = write_tasks_file(tmp_path / "tasks.json")
    events_file = write_events_file(tmp_path / "events.jsonl")
    buffer = io.StringIO()
    console = Console(file=buffer, width=CONSOLE_WIDTH)

    exit_code = app.run_dashboard(tasks_file, events_file, console=console)

    assert exit_code == 0
    assert "Backlog" in buffer.getvalue()


def test_main_once_returns_zero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    tasks_file = write_tasks_file(tmp_path / "tasks.json")
    events_file = write_events_file(tmp_path / "events.jsonl")

    exit_code = main(
        [
            "--once",
            "--tasks-file",
            str(tasks_file),
            "--events-file",
            str(events_file),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "Backlog" in captured.out
    assert "Last events" in captured.out


def test_main_rejects_unknown_flag() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--definitely-not-a-flag"])

    assert excinfo.value.code != 0


def test_main_rejects_non_positive_refresh_rate() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--refresh-per-second", "0"])

    assert excinfo.value.code != 0
