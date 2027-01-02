"""Command-line entry point of the read-only harness dashboard.

``python -m harness_tui`` parses the command line and hands the options over
to :func:`harness_tui.app.run_dashboard`; all dashboard logic lives in the
application module.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from harness_tui import app


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser of the dashboard command."""
    parser = argparse.ArgumentParser(
        prog="python -m harness_tui",
        description="Read-only Rich dashboard for the OpenCode agent harness",
    )
    parser.add_argument(
        "--tasks-file",
        type=Path,
        default=app.DEFAULT_TASKS_FILE,
        help="Path to the task backlog JSON file (default: harness/tasks.json).",
    )
    parser.add_argument(
        "--events-file",
        type=Path,
        default=app.DEFAULT_EVENTS_FILE,
        help="Path to the JSONL event log (default: harness/events.jsonl).",
    )
    parser.add_argument(
        "--refresh-per-second",
        type=float,
        default=2.0,
        help="Number of live refreshes per second (default: 2.0).",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Print a single snapshot and exit instead of showing the live view.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the dashboard command and return its exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    refresh_per_second: float = args.refresh_per_second
    if refresh_per_second <= 0:
        parser.error("--refresh-per-second must be greater than 0")

    once: bool = args.once
    return app.run_dashboard(
        args.tasks_file,
        args.events_file,
        refresh_per_second=refresh_per_second,
        once=once,
    )


if __name__ == "__main__":
    sys.exit(main())
