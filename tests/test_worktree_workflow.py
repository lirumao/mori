"""End-to-end tests for the Worktree workflow on real temporary Git repos."""

from __future__ import annotations

from pathlib import Path

import pytest

from mori import git_ops
from mori.git_ops import GitError, RepoContext, detect_repo_context
from mori.tools import ToolExecutor
from tests.conftest import make_ui


def test_worktree_env_copy_strict_allowlist_and_no_overwrite(git_repo: RepoContext) -> None:
    (git_repo.root_dir / ".gitignore").write_text(".env*\n", encoding="utf-8")
    git_ops.commit_changes(git_repo, message="chore: 忽略 env 文件")

    # Prepare env files in main repo
    (git_repo.root_dir / ".env").write_text("MAIN_ENV=1\n", encoding="utf-8")
    (git_repo.root_dir / ".env.local").write_text("LOCAL_ENV=1\n", encoding="utf-8")
    (git_repo.root_dir / ".env.prod").write_text("PROD_SECRET=1\n", encoding="utf-8")
    (git_repo.root_dir / ".env.example").write_text("EXAMPLE=1\n", encoding="utf-8")

    # Track a pre-existing .env in a branch to verify no overwrite
    wt_res = git_ops.create_worktree(git_repo, "feat/login")
    wt_path = Path(wt_res["path"])
    assert wt_path.name == f"{git_repo.root_dir.name}-feat-login"
    assert (wt_path / ".env").read_text(encoding="utf-8") == "MAIN_ENV=1\n"
    assert (wt_path / ".env.local").read_text(encoding="utf-8") == "LOCAL_ENV=1\n"
    # Strictly no wildcard expansion
    assert not (wt_path / ".env.prod").exists()
    assert not (wt_path / ".env.example").exists()
    assert set(wt_res["copied_env_files"]) == {".env", ".env.local"}

    # Verify target directory already exists is blocked
    with pytest.raises(GitError, match="已存在"):
        git_ops.create_worktree(git_repo, "feat/login")

    # Verify associating an existing free branch works
    git_ops.create_branch(git_repo, "feat/existing")
    # Put a tracked .env on feat/existing to test no-overwrite
    (git_repo.root_dir / ".env").write_text("BRANCH_ENV=keep\n", encoding="utf-8")
    git_ops.run_git(["add", "-f", ".env"], cwd=git_repo.root_dir, check=True)
    git_ops.commit_changes(git_repo, message="chore: 保留分支自带 env")
    git_ops.switch_branch(git_repo, "main")
    (git_repo.root_dir / ".env").write_text("MAIN_ENV=1\n", encoding="utf-8")

    wt2 = git_ops.create_worktree(git_repo, "feat/existing")
    wt2_path = Path(wt2["path"])
    assert (wt2_path / ".env").read_text(encoding="utf-8") == "BRANCH_ENV=keep\n"
    assert ".env" not in wt2["copied_env_files"]
    assert ".env.local" in wt2["copied_env_files"]


def test_diff_summary_untracked_lockfile_filter_and_4000_truncation(git_repo: RepoContext) -> None:
    # Create tracked lockfile and tracked code file
    (git_repo.root_dir / "package-lock.json").write_text('{"v": 1}\n', encoding="utf-8")
    (git_repo.root_dir / "app.py").write_text("x = 1\n", encoding="utf-8")
    git_ops.commit_changes(git_repo, message="chore: 添加基础文件")

    # Modify lockfile, modify app.py with large diff (>5000 chars), and add untracked file
    (git_repo.root_dir / "package-lock.json").write_text('{"v": 2, "noise": "abc"}\n', encoding="utf-8")
    big_lines = "\n".join(f"line_{i} = 'payload_data_content_{i}'" for i in range(300))
    (git_repo.root_dir / "app.py").write_text(big_lines + "\n", encoding="utf-8")
    (git_repo.root_dir / "new_untracked.txt").write_text("hello\n", encoding="utf-8")

    summary = git_ops.get_diff_summary(git_repo)
    assert "new_untracked.txt" in summary["untracked_files"]
    assert "package-lock.json" in summary["filtered_files"]
    assert "package-lock.json" not in summary["diff"]
    assert summary["truncated"] is True
    assert len(summary["diff"]) <= 4000


def test_worktree_commit_squash_merge_and_safe_removal(git_repo: RepoContext) -> None:
    wt_res = git_ops.create_worktree(git_repo, "feat/sandbox")
    wt_path = Path(wt_res["path"])

    # Launch context inside the worktree subdirectory
    wt_ctx = detect_repo_context(wt_path)
    assert wt_ctx.root_dir == git_repo.root_dir
    assert wt_ctx.cwd == wt_path

    # Modify file inside worktree and commit with path=None (defaults to cwd=wt_path)
    (wt_path / "feature.py").write_text("print('sandbox')\n", encoding="utf-8")
    c_res = git_ops.commit_changes(wt_ctx, path=None, message="feat: 在沙盒中新增功能")
    assert c_res["branch"] == "feat/sandbox"
    assert c_res["is_clean"] is True

    # Squash merge back to main
    m_res = git_ops.merge_branch_to_main(wt_ctx, "feat/sandbox", "feat: 合并沙盒功能")
    assert m_res["success"] is True
    assert (git_repo.root_dir / "feature.py").exists()

    # Safe removal via L2 gate (first "y" removes worktree & tries -d, second "y" confirms -D)
    ui, _ = make_ui(["y", "y"])
    executor = ToolExecutor(git_repo, ui)
    rm_res = executor.execute("remove_worktree", {"branch_name": "feat/sandbox"})
    assert rm_res["worktree_removed"] is True
    assert rm_res["branch_deleted"] is True
    assert not wt_path.exists()
