from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

ROOT: Path = Path(__file__).resolve().parent
DEFAULT_TASKS_FILE: Path = ROOT / "tasks.json"
DEFAULT_EVENTS_FILE: Path = ROOT / "events.jsonl"
WORKTREES_DIR: Path = ROOT / ".worktrees"

MAX_DETAIL_LEN: int = 200

DEFAULT_ORCHESTRATOR_MODEL: str = "ollama/glm-5.4:cloud"
DEFAULT_IMPLEMENTER_MODEL: str = "ollama/minimax-m3.1-flash:cloud"
DEFAULT_REVIEWER_MODEL: str = "ollama/deepseek-v4.1-flash:cloud"
DEFAULT_MAX_ATTEMPTS: int = 3

DEFAULT_GATES: tuple[tuple[str, ...], ...] = (
    ("ruff", "check", "."),
    ("ruff", "format", "--check", "."),
    ("mypy", "--strict", "src"),
    ("pytest", "-q"),
)

TaskStatus = Literal["todo", "in_progress", "done", "blocked"]


@dataclass(slots=True)
class Task:
    """Single scoped unit of work in the harness backlog."""

    id: str
    title: str
    spec: str
    files_owned: list[str]
    depends_on: list[str] = field(default_factory=list)
    verify: str | None = None
    status: TaskStatus = "todo"
    attempts: int = 0
    replanned: bool = False
    last_error: str | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Task:
        return cls(
            id=str(raw["id"]),
            title=str(raw["title"]),
            spec=str(raw["spec"]),
            files_owned=[str(p) for p in raw.get("files_owned", [])],
            depends_on=[str(dep) for dep in raw.get("depends_on", [])],
            verify=str(raw["verify"]) if raw.get("verify") else None,
            status=raw.get("status", "todo"),
            attempts=int(raw.get("attempts", 0)),
            replanned=bool(raw.get("replanned", False)),
            last_error=str(raw["last_error"]) if raw.get("last_error") else None,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True, frozen=True)
class GateResult:
    """Outcome of running deterministic checks (lint, typecheck, tests)."""

    passed: bool
    error_output: str = ""


@dataclass(slots=True, frozen=True)
class ReviewResult:
    """Outcome of the fresh-context read-only diff review."""

    passed: bool
    issues: list[str] = field(default_factory=list)


@dataclass(slots=True, frozen=True)
class HarnessEvent:
    """Single structured record appended to the JSONL harness event log."""

    event: str
    ts: float
    task: str | None = None
    attempt: int | None = None
    duration_s: float | None = None
    detail: str | None = None


@dataclass(slots=True, frozen=True)
class HarnessConfig:
    """Runtime configuration parsed from CLI arguments."""

    goal: str | None
    tasks_file: Path
    events_file: Path
    plan_only: bool
    max_attempts: int
    orchestrator_model: str
    implementer_model: str
    reviewer_model: str


def run_cmd(
    cmd: list[str] | tuple[str, ...],
    cwd: Path = ROOT,
    check: bool = False,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, check=check)


def load_tasks(tasks_file: Path) -> list[Task]:
    raw_data: dict[str, Any] = json.loads(tasks_file.read_text(encoding="utf-8"))
    raw_tasks: list[dict[str, Any]] = raw_data.get("tasks", [])
    return [Task.from_dict(item) for item in raw_tasks]


def save_tasks(tasks_file: Path, tasks: list[Task]) -> None:
    payload: dict[str, list[dict[str, Any]]] = {
        "tasks": [task.to_dict() for task in tasks],
    }
    tasks_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def append_event(events_file: Path, event: HarnessEvent) -> None:
    """Append one event as a single JSON line; never truncate or rewrite the log."""
    events_file.parent.mkdir(parents=True, exist_ok=True)
    with events_file.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(asdict(event), sort_keys=True) + "\n")


def emit_event(
    events_file: Path,
    event: str,
    *,
    task: str | None = None,
    attempt: int | None = None,
    duration_s: float | None = None,
    detail: str | None = None,
) -> None:
    """Stamp the current time on an event and append it to the event log."""
    append_event(
        events_file,
        HarnessEvent(
            event=event,
            ts=time.time(),
            task=task,
            attempt=attempt,
            duration_s=duration_s,
            detail=detail,
        ),
    )


def clip_detail(text: str) -> str:
    """Trim a detail string to MAX_DETAIL_LEN characters."""
    return text[:MAX_DETAIL_LEN]


def first_line(text: str) -> str:
    """Return the first non-empty line of text, stripped."""
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return ""


def first_issue(review_result: ReviewResult) -> str:
    """Return the first reviewer issue, or an empty string when none exist."""
    return review_result.issues[0] if review_result.issues else ""


def ready_tasks(tasks: list[Task]) -> list[Task]:
    done_ids: set[str] = {task.id for task in tasks if task.status == "done"}
    return [
        task
        for task in tasks
        if task.status == "todo" and all(dep in done_ids for dep in task.depends_on)
    ]


def ensure_worktree(task_id: str) -> Path:
    worktree_path: Path = WORKTREES_DIR / task_id
    branch_name: str = f"task/{task_id}"
    if not worktree_path.exists():
        WORKTREES_DIR.mkdir(exist_ok=True)
        run_cmd(["git", "worktree", "add", str(worktree_path), "-B", branch_name], check=True)
    return worktree_path


def cleanup_worktree(task_id: str, merge: bool) -> None:
    worktree_path: Path = WORKTREES_DIR / task_id
    branch_name: str = f"task/{task_id}"
    if merge:
        run_cmd(["git", "add", "-A"], cwd=worktree_path)
        run_cmd(["git", "commit", "-m", f"Complete {task_id}"], cwd=worktree_path)
        run_cmd(
            ["git", "merge", "--no-ff", branch_name, "-m", f"Merge {task_id}"],
            cwd=ROOT,
            check=True,
        )
    run_cmd(["git", "worktree", "remove", "--force", str(worktree_path)], cwd=ROOT)
    if merge:
        run_cmd(["git", "branch", "-D", branch_name], cwd=ROOT)


def run_orchestrator(goal: str, model: str, tasks_file: Path) -> None:
    prompt: str = (
        f"Goal: {goal}\n"
        f"Inspect the repository structure and write a clean, non-overlapping backlog "
        f"to {tasks_file.name} following AGENTS.md."
    )
    res: subprocess.CompletedProcess[str] = run_cmd(
        ["opencode", "run", "--auto", "--archived", "--model", model, prompt],
        cwd=ROOT,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Orchestrator failed: {res.stderr or res.stdout}")


def replan_blocked_task(
    task: Task,
    max_attempts: int,
    model: str,
    tasks_file: Path,
) -> None:
    prompt: str = (
        f"Task {task.id} ({task.title}) failed {max_attempts} times.\n"
        f"Last error:\n{task.last_error or 'No error recorded.'}\n\n"
        f"Update {tasks_file.name}: split this task into smaller tasks or refine its "
        "spec and files_owned, set status to 'todo', attempts to 0, and replanned to true."
    )
    res: subprocess.CompletedProcess[str] = run_cmd(
        ["opencode", "run", "--auto", "--archived", "--model", model, prompt],
        cwd=ROOT,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Re-plan failed: {res.stderr or res.stdout}")


def run_gates(cwd: Path, extra_cmd: str | None) -> GateResult:
    for cmd in DEFAULT_GATES:
        res: subprocess.CompletedProcess[str] = run_cmd(cmd, cwd=cwd)
        if res.returncode != 0:
            output: str = f"$ {' '.join(cmd)}\n{res.stdout}\n{res.stderr}".strip()
            return GateResult(passed=False, error_output=output[-3000:])
    if extra_cmd:
        res = subprocess.run(
            extra_cmd,
            cwd=cwd,
            shell=True,
            text=True,
            capture_output=True,
        )
        if res.returncode != 0:
            output = f"$ {extra_cmd}\n{res.stdout}\n{res.stderr}".strip()
            return GateResult(passed=False, error_output=output[-3000:])
    return GateResult(passed=True)


def run_implementer(task: Task, worktree_path: Path, model: str) -> None:
    prompt: str = (
        f"Task {task.id}: {task.title}\nSpec: {task.spec}\nfiles_owned: {task.files_owned}\n"
    )
    if task.last_error:
        prompt += f"\nPrevious attempt failed with:\n{task.last_error}\nFix this cleanly."
    res: subprocess.CompletedProcess[str] = run_cmd(
        [
            "opencode",
            "run",
            "--auto",
            "--archived",
            "--model",
            model,
            "--dir",
            str(worktree_path),
            prompt,
        ],
        cwd=worktree_path,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Implementer failed: {res.stderr or res.stdout}")


def run_reviewer(task: Task, worktree_path: Path, model: str) -> ReviewResult:
    diff: str = run_cmd(["git", "diff", "HEAD"], cwd=worktree_path).stdout
    if not diff.strip():
        return ReviewResult(passed=False, issues=["Empty git diff: no changes were made."])

    prompt: str = (
        f"Task {task.id}: {task.title}\n"
        f"Spec: {task.spec}\n\n"
        f"Diff:\n```diff\n{diff[:12000]}\n```\n"
        'Return ONLY JSON: {"pass": bool, "issues": [str]}'
    )
    res: subprocess.CompletedProcess[str] = run_cmd(
        [
            "opencode",
            "run",
            "--archived",
            "--model",
            model,
            "--dir",
            str(worktree_path),
            prompt,
        ],
        cwd=worktree_path,
    )
    text: str = res.stdout.strip()
    start: int = text.find("{")
    end: int = text.rfind("}") + 1
    if start == -1 or end == 0:
        return ReviewResult(passed=False, issues=[f"Reviewer returned non-JSON: {text[:400]}"])

    verdict: dict[str, Any] = json.loads(text[start:end])
    return ReviewResult(
        passed=bool(verdict.get("pass")),
        issues=[str(issue) for issue in verdict.get("issues", [])],
    )


def handle_failure(
    task: Task,
    tasks: list[Task],
    config: HarnessConfig,
    error_message: str,
) -> None:
    task.last_error = error_message
    if task.attempts >= config.max_attempts:
        task.status = "blocked"
        save_tasks(config.tasks_file, tasks)
        if not task.replanned:
            print(f"[{task.id}] Hit max attempts; invoking Orchestrator to re-plan.")
            emit_event(
                config.events_file,
                "replan_requested",
                task=task.id,
                attempt=task.attempts,
                detail=clip_detail(f"attempts={task.attempts}"),
            )
            replan_blocked_task(
                task=task,
                max_attempts=config.max_attempts,
                model=config.orchestrator_model,
                tasks_file=config.tasks_file,
            )
    else:
        task.status = "todo"
        save_tasks(config.tasks_file, tasks)


def parse_args(argv: list[str] | None = None) -> HarnessConfig:
    parser = argparse.ArgumentParser(
        description="Lightweight OpenCode + Ollama agent harness loop.",
    )
    parser.add_argument(
        "goal",
        nargs="?",
        default=None,
        help="High-level goal for the Orchestrator to decompose into tasks.json.",
    )
    parser.add_argument(
        "--plan-only",
        action="store_true",
        help="Generate tasks.json via the Orchestrator and exit without running Implementers.",
    )
    parser.add_argument(
        "--tasks-file",
        type=Path,
        default=DEFAULT_TASKS_FILE,
        help="Path to the task backlog JSON file (default: tasks.json).",
    )
    parser.add_argument(
        "--events-file",
        type=Path,
        default=DEFAULT_EVENTS_FILE,
        help="Path to the JSONL event log (default: events.jsonl).",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=DEFAULT_MAX_ATTEMPTS,
        help="Max implementer retries per task before re-planning (default: 3).",
    )
    parser.add_argument(
        "--orchestrator-model",
        type=str,
        default=DEFAULT_ORCHESTRATOR_MODEL,
        help=f"Ollama model for planning/re-planning (default: {DEFAULT_ORCHESTRATOR_MODEL}).",
    )
    parser.add_argument(
        "--reviewer-model",
        type=str,
        default=DEFAULT_REVIEWER_MODEL,
        help=f"Ollama model for diff review (default: {DEFAULT_REVIEWER_MODEL}).",
    )
    parser.add_argument(
        "--implementer-model",
        type=str,
        default=DEFAULT_IMPLEMENTER_MODEL,
        help=f"Ollama model for implementation (default: {DEFAULT_IMPLEMENTER_MODEL}).",
    )
    args = parser.parse_args(argv)
    return HarnessConfig(
        goal=args.goal,
        tasks_file=args.tasks_file.resolve(),
        events_file=args.events_file.resolve(),
        plan_only=args.plan_only,
        max_attempts=args.max_attempts,
        orchestrator_model=args.orchestrator_model,
        implementer_model=args.implementer_model,
        reviewer_model=args.reviewer_model,
    )


def main(argv: list[str] | None = None) -> int:
    config: HarnessConfig = parse_args(argv)

    if config.goal is not None:
        print(f"Planning backlog in {config.tasks_file} for goal: {config.goal}")
        run_orchestrator(
            goal=config.goal,
            model=config.orchestrator_model,
            tasks_file=config.tasks_file,
        )
        if config.plan_only:
            print(f"--plan-only set. Review {config.tasks_file} and re-run without --plan-only.")
            return 0
    elif not config.tasks_file.exists():
        print(f"Missing {config.tasks_file}. Provide a goal to generate it.")
        return 1
    elif config.plan_only:
        print("--plan-only requires a goal argument.")
        return 1

    while True:
        tasks: list[Task] = load_tasks(config.tasks_file)
        queue: list[Task] = ready_tasks(tasks)
        if not queue:
            remaining: list[Task] = [t for t in tasks if t.status != "done"]
            if remaining:
                ids: list[str] = [t.id for t in remaining]
                print(f"Stopped with {len(remaining)} unfinished task(s): {ids}")
                emit_event(
                    config.events_file,
                    "loop_stopped",
                    detail=clip_detail(f"unfinished: {ids}"),
                )
                return 1
            print("All tasks completed.")
            emit_event(config.events_file, "loop_completed")
            return 0

        task: Task = queue[0]
        task.status = "in_progress"
        task.attempts += 1
        started_at: float = time.time()
        emit_event(
            config.events_file,
            "task_started",
            task=task.id,
            attempt=task.attempts,
        )
        save_tasks(config.tasks_file, tasks)

        print(f"[{task.id}] Attempt {task.attempts}/{config.max_attempts}: {task.title}")
        worktree_path: Path = ensure_worktree(task.id)

        try:
            run_implementer(task=task, worktree_path=worktree_path, model=config.implementer_model)

            gate_result: GateResult = run_gates(cwd=worktree_path, extra_cmd=task.verify)
            if not gate_result.passed:
                print(f"[{task.id}] Gate failed.")
                emit_event(
                    config.events_file,
                    "gate_failed",
                    task=task.id,
                    attempt=task.attempts,
                    duration_s=round(time.time() - started_at, 3),
                    detail=clip_detail(first_line(gate_result.error_output)),
                )
                handle_failure(task, tasks, config, gate_result.error_output)
                continue

            review_result: ReviewResult = run_reviewer(
                task=task,
                worktree_path=worktree_path,
                model=config.reviewer_model,
            )
            if not review_result.passed:
                issues_text: str = "Reviewer issues:\n- " + "\n- ".join(review_result.issues)
                print(f"[{task.id}] Review failed.")
                emit_event(
                    config.events_file,
                    "review_failed",
                    task=task.id,
                    attempt=task.attempts,
                    duration_s=round(time.time() - started_at, 3),
                    detail=clip_detail(first_issue(review_result)),
                )
                handle_failure(task, tasks, config, issues_text)
                continue

            cleanup_worktree(task.id, merge=True)
            task.status = "done"
            task.last_error = None
            save_tasks(config.tasks_file, tasks)
            emit_event(
                config.events_file,
                "task_completed",
                task=task.id,
                attempt=task.attempts,
                duration_s=round(time.time() - started_at, 3),
            )
            print(f"[{task.id}] Merged & done.")
        except Exception as exc:
            print(f"[{task.id}] Error: {exc}")
            emit_event(
                config.events_file,
                "task_failed",
                task=task.id,
                attempt=task.attempts,
                duration_s=round(time.time() - started_at, 3),
                detail=clip_detail(f"{type(exc).__name__}: {exc}"),
            )
            handle_failure(task, tasks, config, str(exc)[-2000:])


if __name__ == "__main__":
    sys.exit(main())
