"""Pure Rich rendering of the harness dashboard snapshot.

:func:`render_dashboard` turns a :class:`~harness_tui.stats.DashboardStats`
snapshot into a single :class:`rich.console.Group` that shows every figure the
dashboard is expected to display.  The module is pure rendering: it never
touches the filesystem, never starts a live loop and never mutates the
snapshot it is given, so the same input always renders the same text.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from rich import box
from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from harness_tui.models import HarnessEvent
from harness_tui.stats import CANONICAL_STATUSES, BacklogStats, DashboardStats, EventStats

#: Maximum number of characters kept from a task's ``last_error`` message.
_LAST_ERROR_LIMIT = 80

#: Maximum number of characters kept from an event ``detail``.
_DETAIL_LIMIT = 60


def render_dashboard(stats: DashboardStats) -> RenderableType:
    """Render a dashboard snapshot as one Rich renderable.

    The returned :class:`rich.console.Group` holds, in order, the ``Backlog``,
    ``Active task``, ``Attempts`` and ``Last events`` panels followed by one
    red warning line per diagnostic in ``stats.errors``.
    """
    blocks: list[RenderableType] = [
        _render_backlog(stats.backlog),
        _render_active_task(stats.backlog),
        _render_attempts(stats),
        _render_last_events(stats.event),
    ]
    blocks.extend(_render_warnings(stats.errors))
    return Group(*blocks)


def _render_backlog(backlog: BacklogStats) -> Panel:
    """Render the backlog panel: a total plus one column per status."""
    counts = backlog.status_counts
    statuses = _status_order(counts)
    table = _table()
    table.add_column("Total", justify="right", no_wrap=True)
    for status in statuses:
        table.add_column(status, justify="right", no_wrap=True)
    table.add_row(str(backlog.total), *(str(counts[status]) for status in statuses))
    return Panel(table, title="Backlog")


def _render_active_task(backlog: BacklogStats) -> Panel:
    """Render the active task panel with the blocked task ids."""
    active = backlog.active_task
    lines: list[RenderableType] = []
    if active is None:
        lines.append(Text("idle", style="dim"))
    else:
        lines.append(Text(f"{active.id} - {active.title}"))
        lines.append(Text(f"attempt {active.attempts}"))
        if active.last_error:
            lines.append(Text(_truncate(active.last_error, _LAST_ERROR_LIMIT), style="dim"))
    if backlog.blocked_task_ids:
        lines.append(Text(f"Blocked: {', '.join(backlog.blocked_task_ids)}"))
    return Panel(Group(*lines), title="Active task")


def _render_attempts(stats: DashboardStats) -> Panel:
    """Render the attempts panel: one row of attempt figures."""
    event = stats.event
    table = _table()
    table.add_column("Attempts", justify="right", no_wrap=True)
    table.add_column("Started", justify="right", no_wrap=True)
    table.add_column("Completed", justify="right", no_wrap=True)
    table.add_column("Failures", justify="right", no_wrap=True)
    table.add_column("Avg duration", justify="right", no_wrap=True)
    table.add_row(
        str(stats.backlog.total_attempts),
        str(event.started),
        str(event.completed),
        _format_failures(event.failed, event.failures_by_kind),
        _format_avg_duration(event.avg_duration_s),
    )
    return Panel(table, title="Attempts")


def _render_last_events(event: EventStats) -> Panel:
    """Render the last events panel with one row per recent event."""
    table = _table()
    table.add_column("Time", no_wrap=True)
    table.add_column("Event", no_wrap=True)
    table.add_column("Task", no_wrap=True)
    table.add_column("Attempt", justify="right", no_wrap=True)
    table.add_column("Duration", justify="right", no_wrap=True)
    table.add_column("Detail", overflow="ignore", no_wrap=True)
    if not event.last_events:
        table.add_row(Text("no events yet", style="italic"))
    else:
        for entry in event.last_events:
            table.add_row(*_event_cells(entry))
    return Panel(table, title="Last events")


def _render_warnings(errors: Sequence[str]) -> list[RenderableType]:
    """Render one red warning line per diagnostic."""
    return [Text.assemble(("warning: ", "red"), (error, "")) for error in errors]


def _event_cells(entry: HarnessEvent) -> tuple[RenderableType, ...]:
    """Return the table cells of a single event row."""
    return (
        _format_time(entry.ts),
        entry.event,
        entry.task if entry.task is not None else "-",
        "-" if entry.attempt is None else str(entry.attempt),
        "-" if entry.duration_s is None else _format_duration(entry.duration_s),
        "-" if entry.detail is None else _truncate(entry.detail, _DETAIL_LIMIT),
    )


def _table() -> Table:
    """Return the table style shared by every dashboard table.

    ``pad_edge`` is off so that the wide detail column keeps every character
    it was given: the panel borders already provide the outer spacing.
    """
    return Table(
        box=box.SIMPLE,
        expand=True,
        padding=(0, 1),
        collapse_padding=True,
        pad_edge=False,
    )


def _status_order(counts: Mapping[str, int]) -> tuple[str, ...]:
    """Order status keys: the canonical four first, unknown statuses after."""
    canonical = tuple(status for status in CANONICAL_STATUSES if status in counts)
    unknown = tuple(status for status in counts if status not in CANONICAL_STATUSES)
    return canonical + unknown


def _format_time(ts: float) -> str:
    """Format an event timestamp as local ``HH:MM:SS``."""
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S")


def _format_duration(duration_s: float) -> str:
    """Format a duration as ``<x.x>s``."""
    return f"{duration_s:.1f}s"


def _format_avg_duration(avg_duration_s: float | None) -> str:
    """Format the average duration as ``<x.xxx>s`` or ``n/a``."""
    if avg_duration_s is None:
        return "n/a"
    return f"{avg_duration_s:.3f}s"


def _format_failures(failed: int, failures_by_kind: Mapping[str, int]) -> str:
    """Format the failure count with its per-kind breakdown."""
    if not failures_by_kind:
        return str(failed)
    breakdown = ", ".join(f"{kind}={count}" for kind, count in sorted(failures_by_kind.items()))
    return f"{failed} ({breakdown})"


def _truncate(text: str, limit: int) -> str:
    """Cut ``text`` down to at most ``limit`` characters."""
    return text if len(text) <= limit else text[:limit]
