"""Tests for high-risk boundaries, conflict recovery, remote sync, 0-commit repo, and Windows lock errors."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from mori import git_ops
from mori.git_ops import GitError, RepoContext, detect_repo_context, run_git
from mori.main import ensure_git_context
from tests.conftest import make_ui


def test_merge_refuses_dirty_main_or_dirty_worktree(git_repo: RepoContext) -> None:
    wt = git_ops.create_worktree(git_repo, "feat/dirty-check")
    wt_path = Path(wt["path"])

    # Dirty worktree blocks merge
    (wt_path / "uncommitted.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(GitError, match="未提交改动"):
        git_ops.merge_branch_to_main(git_repo, "feat/dirty-check", "feat: should fail")

    # Clean worktree, dirty main blocks merge
    (wt_path / "uncommitted.txt").unlink()
    (git_repo.root_dir / "main_dirty.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(GitError, match="未提交的改动"):
        git_ops.merge_branch_to_main(git_repo, "feat/dirty-check", "feat: should fail")


def test_merge_conflict_auto_resets_clean_and_lists_files(git_repo: RepoContext) -> None:
    # Create a shared file on main
    shared = git_repo.root_dir / "shared.txt"
    shared.write_text("line1\noriginal\nline3\n", encoding="utf-8")
    git_ops.commit_changes(git_repo, message="chore: 添加共享文件")

    # Branch off and modify line 2
    git_ops.create_branch(git_repo, "feat/conflict-branch")
    shared.write_text("line1\nfrom-feature\nline3\n", encoding="utf-8")
    git_ops.commit_changes(git_repo, message="feat: 分支修改第二行")

    # Switch back to main and modify same line 2
    git_ops.switch_branch(git_repo, "main")
    shared.write_text("line1\nfrom-main\nline3\n", encoding="utf-8")
    git_ops.commit_changes(git_repo, message="fix: 主分支修改第二行")

    # Squash merge should detect conflict, collect filename, and reset --merge to clean
    res = git_ops.merge_branch_to_main(git_repo, "feat/conflict-branch", "feat: 合并冲突测试")
    assert res["success"] is False
    assert res["conflict"] is True
    assert "shared.txt" in res["conflict_files"]

    # Main repo must be completely clean after auto reset --merge
    status = git_ops.get_repo_status(git_repo)
    assert status["is_clean"] is True
    assert shared.read_text(encoding="utf-8") == "line1\nfrom-main\nline3\n"


def test_sync_remote_forbids_force_auto_upstream_and_diverged_pull(
    git_repo: RepoContext, tmp_path: Path
) -> None:
    # 1. Force action is strictly rejected
    with pytest.raises(GitError, match="仅允许"):
        git_ops.sync_remote(git_repo, action="push --force")

    # 2. Set up a real local bare remote
    bare_dir = tmp_path / "origin.git"
    bare_dir.mkdir()
    run_git(["init", "--bare", "-b", "main"], cwd=bare_dir, check=True)
    run_git(["remote", "add", "origin", str(bare_dir)], cwd=git_repo.root_dir, check=True)

    # Push with no upstream -> auto `-u origin main`
    push_res = git_ops.sync_remote(git_repo, action="push")
    assert push_res["success"] is True
    assert push_res["set_upstream"] is True

    # 3. Create divergence via a second clone pushing to origin
    other_clone = tmp_path / "other_clone"
    run_git(["clone", str(bare_dir), str(other_clone)], cwd=tmp_path, check=True)
    run_git(["config", "user.name", "Other"], cwd=other_clone, check=True)
    run_git(["config", "user.email", "other@mori.local"], cwd=other_clone, check=True)
    (other_clone / "remote_file.txt").write_text("remote\n", encoding="utf-8")
    run_git(["add", "-A"], cwd=other_clone, check=True)
    run_git(["commit", "-m", "feat: 远程新提交"], cwd=other_clone, check=True)
    run_git(["push"], cwd=other_clone, check=True)

    # Local commit on main to diverge
    (git_repo.root_dir / "local_file.txt").write_text("local\n", encoding="utf-8")
    git_ops.commit_changes(git_repo, message="feat: 本地分叉提交")

    # pull --ff-only must not force-merge and must return friendly diverged response
    pull_res = git_ops.sync_remote(git_repo, action="pull")
    assert pull_res["success"] is False
    assert pull_res["diverged"] is True
    assert "分叉" in pull_res["message"]


def test_empty_repo_zero_commits_graceful_degradation(empty_git_repo: RepoContext) -> None:
    assert empty_git_repo.has_commits is False

    status = git_ops.get_repo_status(empty_git_repo)
    assert status["has_commits"] is False
    assert "0 commits" in status.get("note", "")

    diff = git_ops.get_diff_summary(empty_git_repo)
    assert diff["has_commits"] is False

    hist = git_ops.get_recent_history(empty_git_repo)
    assert hist["has_commits"] is False
    assert hist["commits"] == []

    tree = git_ops.get_project_tree(empty_git_repo)
    assert tree["total_tracked_files"] == 0


def test_non_git_dir_startup_prompt(tmp_path: Path) -> None:
    non_git = tmp_path / "plain_dir"
    non_git.mkdir()

    # Decline git init -> returns None cleanly
    ui_no, _ = make_ui()
    ctx_none = ensure_git_context(non_git, ui_no, input_fn=lambda _: "n")
    assert ctx_none is None
    assert not (non_git / ".git").exists()

    # Accept git init -> initializes and returns RepoContext (0 commits)
    ui_yes, _ = make_ui()
    ctx_ok = ensure_git_context(non_git, ui_yes, input_fn=lambda _: "y")
    assert ctx_ok is not None
    assert ctx_ok.has_commits is False


def test_remove_worktree_windows_lock_error_friendly_hint(git_repo: RepoContext) -> None:
    git_ops.create_worktree(git_repo, "feat/win-lock")
    real_run_git = git_ops.run_git

    def _fake_run_git(args: list[str], cwd: Path | str, check: bool = True):
        if args[:2] == ["worktree", "remove"]:
            raise PermissionError("The process cannot access the file because it is being used by another process")
        return real_run_git(args, cwd, check=check)

    with patch("mori.git_ops.run_git", side_effect=_fake_run_git):
        with pytest.raises(GitError) as exc_info:
            git_ops.remove_worktree(git_repo, "feat/win-lock")
    assert "占用" in str(exc_info.value)


def test_update_gitignore_create_dedupe_and_cancel(git_repo: RepoContext) -> None:
    from mori.tools import ToolExecutor

    # Cancel with 'n' leaves .gitignore untouched
    ui_no, _ = make_ui(["n"])
    res_no = ToolExecutor(git_repo, ui_no).execute(
        "update_gitignore", {"rules": ["__pycache__/", ".env"]}
    )
    assert res_no.get("cancelled") is True
    assert not (git_repo.root_dir / ".gitignore").exists()

    # Confirm with 'y' creates .gitignore
    ui_yes, _ = make_ui(["y"])
    res1 = ToolExecutor(git_repo, ui_yes).execute(
        "update_gitignore", {"rules": ["__pycache__/", ".env"]}
    )
    assert res1["created"] is True
    assert res1["added_rules"] == ["__pycache__/", ".env"]

    # Append with overlap deduplicates cleanly
    ui_yes2, _ = make_ui(["y"])
    res2 = ToolExecutor(git_repo, ui_yes2).execute(
        "update_gitignore", {"rules": [".env", "node_modules/", "*.log"]}
    )
    assert res2["created"] is False
    assert res2["added_rules"] == ["node_modules/", "*.log"]
    assert res2["skipped_duplicates"] == 1
    content = (git_repo.root_dir / ".gitignore").read_text(encoding="utf-8")
    assert content.count(".env") == 1
    assert "node_modules/" in content
