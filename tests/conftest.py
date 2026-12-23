"""Shared pytest fixtures for mori tests."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Iterator

import pytest
from rich.console import Console

from mori.git_ops import RepoContext, detect_repo_context, run_git
from mori.ui import MoriUI


def make_ui(answers: list[str] | None = None) -> tuple[MoriUI, io.StringIO]:
    """Create a non-interactive MoriUI backed by scripted answers and a StringIO buffer."""
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=100, highlight=False)
    it: Iterator[str] = iter(answers or [])

    def _input(prompt: str = "") -> str:
        try:
            return next(it)
        except StopIteration:
            return "n"

    return MoriUI(console=console, input_fn=_input), buf


def init_test_repo(repo_dir: Path, initial_commit: bool = True, branch: str = "main") -> RepoContext:
    """Create a real temporary Git repository with user config and optional initial commit."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    run_git(["init", "-b", branch], cwd=repo_dir, check=True)
    run_git(["config", "user.name", "Mori Tester"], cwd=repo_dir, check=True)
    run_git(["config", "user.email", "tester@mori.local"], cwd=repo_dir, check=True)

    if initial_commit:
        (repo_dir / "README.md").write_text("# Demo Repo\n", encoding="utf-8")
        run_git(["add", "-A"], cwd=repo_dir, check=True)
        run_git(["commit", "-m", "chore: 初始化仓库"], cwd=repo_dir, check=True)

    return detect_repo_context(repo_dir)


@pytest.fixture
def git_repo(tmp_path: Path) -> RepoContext:
    return init_test_repo(tmp_path / "demo_repo", initial_commit=True, branch="main")


@pytest.fixture
def empty_git_repo(tmp_path: Path) -> RepoContext:
    return init_test_repo(tmp_path / "empty_repo", initial_commit=False, branch="main")
