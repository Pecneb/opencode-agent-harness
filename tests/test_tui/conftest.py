"""Shared fixtures for the harness TUI test suite."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT: Path = Path(__file__).resolve().parents[2]
LOOP_PATH: Path = REPO_ROOT / "harness" / "loop.py"


@pytest.fixture(scope="session")
def harness_loop() -> ModuleType:
    """Load harness/loop.py as a module without triggering its __main__ block."""
    spec = importlib.util.spec_from_file_location("harness_loop", LOOP_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module
