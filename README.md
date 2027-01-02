# OpenCode Agent Harness

A lightweight, self-looping agent harness for **OpenCode** powered by **Ollama** open-weight cloud models.

Instead of letting a single long-running agent accumulate context drift, `loop.py` acts as a thin, typed Python conductor. It decomposes a high-level goal into a persistent `tasks.json` backlog, executes each task in an isolated **git worktree** with a fresh context window, enforces deterministic quality gates (`ruff`, `mypy --strict`, `pytest`), and runs a read-only diff review using a different model family before merging.

## Architecture

```text
harness/
├── opencode.jsonc              # Ollama provider, model aliases, permissions, CodeGraph toggle
├── AGENTS.md                   # Compact architecture contract (FastAPI/SQLAlchemy/PostGIS)
├── tasks.json                  # Persistent backlog ledger (single source of truth)
├── events.jsonl                # Append-only JSONL event log written by loop.py
├── .opencode/
│   └── agents/
│       ├── orchestrator.md     # Read-only planner -> writes/re-plans tasks.json
│       ├── implementer.md      # Scoped coder -> executes ONE task in an isolated worktree
│       └── reviewer.md         # Read-only reviewer -> inspects git diff vs. task spec
└── loop.py                     # Conductor loop (worktrees, gates, retries, auto re-plan)

src/harness_tui/               # Read-only Rich dashboard (loaders -> stats -> render)
```

### Why This Design Stays Lean

* **Zero context accumulation:** Every task runs in a fresh headless `opencode run` session starting from clean history.
* **Hard gates before LLM review:** `ruff`, `mypy --strict`, and `pytest` run first (0 prompt tokens). Failing output is fed back to the Implementer before the Reviewer is ever called.
* **Safety in config, not prose:** Destructive shell commands (`git push`, `kubectl apply/delete`, `rm -rf`) are physically blocked via OpenCode `permissions` in `opencode.jsonc`.
* **Cross-family review:** By default, `glm-5.4` orchestrates, `minimax-m3.1-flash` implements, and `deepseek-v4.1-flash` reviews diffs to reduce shared blind spots.

## Prerequisites

* **Python 3.11+**
* **Git** (repository must have at least one initial commit so `git worktree` can branch from `HEAD`)
* **OpenCode CLI** installed and available on `PATH`
* **Ollama** running locally or authenticated with cloud models (`ollama list`)
* Project verification tools installed in your target repo environment: `ruff`, `mypy`, `pytest`

## Environment Setup

1. **Verify your Ollama models:**

   ```bash
   ollama list
   ```

   Update the model names in `opencode.jsonc` and defaults in `loop.py` (or pass CLI flags) to match the exact tags available in your account.

2. **Optional: Set up CodeGraph for large repos (>5,000 files):** Skip this for small-to-medium repos to save prompt tokens. On large repositories:

   ```bash
   codegraph init
   ```

   Then flip `"disabled": false` under `mcp.codegraph` in `opencode.jsonc` when running the Orchestrator.

3. **Copy or initialize the harness in your target repository:** Make sure the target repo is a git repository with an initial commit:

   ```bash
   git init
   git add .
   git commit -m "chore: initial commit with agent harness"
   ```

4. **Check your `AGENTS.md` and gates:** Tailor `AGENTS.md` to your target repo's directory map and confirm `DEFAULT_GATES` in `loop.py` matches your project's commands (e.g., `ruff check .`, `ruff format --check .`, `mypy --strict src`, `pytest -q`).

## Usage

### 1. Plan first & inspect the backlog (recommended for larger features)

```bash
python harness/loop.py "Add PostGIS radius search endpoint with Alembic migration" --plan-only
```

Review and tweak `tasks.json` if needed, then execute:

```bash
python harness/loop.py
```

### 2. One-command autopilot (smaller features)

```bash
python harness/loop.py "Add healthcheck endpoint returning DB connectivity"
```

### 3. CLI Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `goal` | `None` | High-level goal for the Orchestrator. Omit to resume an existing `tasks.json`. |
| `--plan-only` | `False` | Generate `tasks.json` and exit without running Implementers. |
| `--tasks-file` | `tasks.json` | Path to the backlog ledger JSON file. |
| `--max-attempts` | `3` | Max Implementer retries before invoking the Orchestrator to re-plan. |
| `--orchestrator-model` | `ollama/glm-5.4` | Model used for planning and re-planning blocked tasks. |
| `--implementer-model` | `ollama/minimax-m3.1-flash` | Model used for task package implementation. |
| `--reviewer-model` | `ollama/deepseek-v4.1-flash` | Model used for read-only diff review. |

### 4. Live dashboard (read-only)

```bash
PYTHONPATH=src python -m harness_tui          # live view, Ctrl+C to exit
PYTHONPATH=src python -m harness_tui --once   # single snapshot and exit
```

The dashboard only reads `harness/tasks.json` and `harness/events.jsonl`; it never writes.
`harness/loop.py` appends every event to `harness/events.jsonl`, so the live view follows the loop.
Use `--tasks-file` / `--events-file` to point at other ledgers and `--refresh-per-second` to change the poll rate.

## How the Loop Works

1. Picks the next ready task (`status == "todo"` and all `depends_on` are `"done"`).
2. Creates an isolated git worktree at `.worktrees/<TASK_ID>` on branch `task/<TASK_ID>`.
3. Runs the **Implementer** with only that task's `spec`, `files_owned`, and any `last_error`.
4. Runs deterministic gates (`ruff`, `mypy --strict`, `pytest`, plus optional task-level `verify`).
5. If gates pass, runs the read-only **Reviewer** against only the task spec and `git diff`.
6. If approved, commits, merges back to the main branch, removes the worktree, and marks the task `"done"`.
7. If a task fails `max_attempts` times, the **Orchestrator** is called once to split or refine it (`replanned: true`) before escalating.