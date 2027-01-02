"""Read-only dashboard application for the OpenCode agent harness.

This module wires the pure layers of the dashboard together:

* :func:`harness_tui.loader.load_tasks` and :func:`harness_tui.loader.load_events`
  read the backlog ledger and the event log,
* :func:`harness_tui.stats.compute_dashboard_stats` aggregates the figures,
* :func:`harness_tui.render.render_dashboard` turns the snapshot into panels.

:func:`run_dashboard` adds the live view on top of that pipeline.  The files
are re-read on every refresh through the ``get_renderable`` callback of
:class:`rich.live.Live`; nothing is cached, no watcher runs, no thread is
started and no file is ever written.
"""

from __future__ import annotations

import time
from pathlib import Path

from rich.console import Console, RenderableType
from rich.live import Live

from harness_tui.loader import load_events, load_tasks
from harness_tui.render import render_dashboard
from harness_tui.stats import compute_dashboard_stats

#: Root of the repository, i.e. the parent of ``src/``.
REPO_ROOT: Path = Path(__file__).resolve().parents[2]

#: Default location of the task backlog ledger.
DEFAULT_TASKS_FILE: Path = REPO_ROOT / "harness" / "tasks.json"

#: Default location of the append-only event log.
DEFAULT_EVENTS_FILE: Path = REPO_ROOT / "harness" / "events.jsonl"

#: Length of a single sleep slice; short slices keep Ctrl+C responsive.
_SLEEP_SLICE_SECONDS = 0.05

#: Refreshes performed on a non-terminal console.  Nobody can watch a live
#: display in a pipe, so the snapshot is printed and the dashboard closes.
_NON_TTY_REFRESHES = 3


def build_dashboard(tasks_file: Path, events_file: Path) -> RenderableType:
    """Build one dashboard snapshot from the backlog and the event log.

    Both files are read through the tolerant loaders, so a missing,
    unreadable or malformed file only adds a warning to the snapshot instead
    of raising.  The returned renderable is the group of panels produced by
    :func:`harness_tui.render.render_dashboard`.
    """
    tasks, tasks_error = load_tasks(tasks_file)
    events, events_error = load_events(events_file)
    errors = [error for error in (tasks_error, events_error) if error is not None]
    stats = compute_dashboard_stats(tasks, events, errors)
    return render_dashboard(stats)


def run_dashboard(
    tasks_file: Path,
    events_file: Path,
    *,
    refresh_per_second: float = 2.0,
    once: bool = False,
    console: Console | None = None,
    max_refreshes: int | None = None,
) -> int:
    """Show the dashboard and return the process exit code.

    With ``once=True`` a single snapshot is printed and the function returns
    immediately; this is the path used by CI, pipes and dumb terminals.
    Otherwise a :class:`rich.live.Live` display is refreshed every
    ``1 / refresh_per_second`` seconds until the user interrupts it with
    Ctrl+C, which leaves the display cleanly and returns ``0``.

    Every refresh re-reads both files through the ``get_renderable``
    callback, so the display always shows the current state of the harness.
    The main thread sleeps between two refreshes, in short slices, so that
    Ctrl+C is handled immediately.

    ``max_refreshes`` bounds the number of refreshes and exists for the
    tests; ``None`` (the default) refreshes until interrupted, except on a
    non-terminal console where the snapshot is printed and the dashboard
    closes after a few refreshes.
    """
    if refresh_per_second <= 0:
        raise ValueError("refresh_per_second must be greater than 0")

    target = console if console is not None else Console()

    if once:
        target.print(build_dashboard(tasks_file, events_file))
        return 0

    budget = max_refreshes
    if budget is None and not target.is_terminal:
        budget = _NON_TTY_REFRESHES

    interval = 1.0 / refresh_per_second
    refreshes = 0
    try:
        with Live(
            get_renderable=lambda: build_dashboard(tasks_file, events_file),
            console=target,
            refresh_per_second=refresh_per_second,
            auto_refresh=False,
        ) as live:
            while True:
                live.refresh()
                refreshes += 1
                if budget is not None and refreshes >= budget:
                    break
                _sleep_in_slices(interval)
    except KeyboardInterrupt:
        return 0
    return 0


def _sleep_in_slices(total_seconds: float) -> None:
    """Sleep ``total_seconds`` in short slices so Ctrl+C stays responsive."""
    remaining = total_seconds
    while remaining > 0:
        time.sleep(min(_SLEEP_SLICE_SECONDS, remaining))
        remaining -= _SLEEP_SLICE_SECONDS
