"""Tests for the JSONL harness event log contract."""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from pathlib import Path
from types import ModuleType

import pytest

EVENT_KEYS: tuple[str, ...] = (
    "attempt",
    "detail",
    "duration_s",
    "event",
    "task",
    "ts",
)


def read_events(events_file: Path) -> list[dict[str, object]]:
    """Return the parsed JSON objects of an event log, one per line."""
    return [
        json.loads(line)
        for line in events_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_append_event_writes_one_json_line(harness_loop: ModuleType, tmp_path: Path) -> None:
    events_file = tmp_path / "events.jsonl"
    event = harness_loop.HarnessEvent(event="task_started", ts=1.25, task="T-001", attempt=1)

    harness_loop.append_event(events_file, event)

    payload = read_events(events_file)
    assert len(payload) == 1
    record = payload[0]
    assert list(record.keys()) == sorted(EVENT_KEYS)
    assert record == {
        "event": "task_started",
        "ts": 1.25,
        "task": "T-001",
        "attempt": 1,
        "duration_s": None,
        "detail": None,
    }


def test_append_event_creates_parent_directory(harness_loop: ModuleType, tmp_path: Path) -> None:
    events_file = tmp_path / "nested" / "dir" / "events.jsonl"

    harness_loop.append_event(
        events_file, harness_loop.HarnessEvent(event="loop_completed", ts=2.0)
    )

    assert events_file.exists()


def test_append_event_is_append_only(harness_loop: ModuleType, tmp_path: Path) -> None:
    events_file = tmp_path / "events.jsonl"
    harness_loop.append_event(events_file, harness_loop.HarnessEvent(event="task_started", ts=1.0))
    harness_loop.append_event(
        events_file, harness_loop.HarnessEvent(event="task_completed", ts=2.0)
    )

    records = read_events(events_file)
    assert len(records) == 2
    assert records[0]["event"] == "task_started"
    assert records[1]["event"] == "task_completed"


def test_emit_event_stamps_ts_and_defaults_to_none(
    harness_loop: ModuleType,
    tmp_path: Path,
) -> None:
    events_file = tmp_path / "events.jsonl"

    harness_loop.emit_event(events_file, "loop_completed")

    records = read_events(events_file)
    assert len(records) == 1
    record = records[0]
    assert record["event"] == "loop_completed"
    assert isinstance(record["ts"], float)
    assert record["task"] is None
    assert record["attempt"] is None
    assert record["duration_s"] is None
    assert record["detail"] is None


def test_emit_event_records_provided_fields(harness_loop: ModuleType, tmp_path: Path) -> None:
    events_file = tmp_path / "events.jsonl"

    harness_loop.emit_event(
        events_file,
        "gate_failed",
        task="T-001",
        attempt=2,
        duration_s=1.5,
        detail="ruff check failed",
    )

    record = read_events(events_file)[0]
    assert record["event"] == "gate_failed"
    assert record["task"] == "T-001"
    assert record["attempt"] == 2
    assert record["duration_s"] == 1.5
    assert record["detail"] == "ruff check failed"


def test_harness_event_is_frozen(harness_loop: ModuleType) -> None:
    event = harness_loop.HarnessEvent(event="task_started", ts=1.0)

    with pytest.raises(FrozenInstanceError):
        event.event = "task_completed"  # type: ignore[misc]


def test_parse_args_default_events_file(harness_loop: ModuleType) -> None:
    config = harness_loop.parse_args([])

    assert config.events_file.name == "events.jsonl"
    assert config.events_file == harness_loop.DEFAULT_EVENTS_FILE


def test_parse_args_honours_events_file_flag(harness_loop: ModuleType, tmp_path: Path) -> None:
    target = tmp_path / "custom.jsonl"

    config = harness_loop.parse_args(["--events-file", str(target)])

    assert config.events_file == target.resolve()


def test_default_events_file_lives_in_harness_dir(harness_loop: ModuleType) -> None:
    assert harness_loop.DEFAULT_EVENTS_FILE == harness_loop.ROOT / "events.jsonl"
    assert harness_loop.DEFAULT_EVENTS_FILE.parent.name == "harness"
