"""End-to-end tests for the normal branch workflow on real temporary Git repos."""

from __future__ import annotations

from pathlib import Path

import pytest

from mori import git_ops
from mori.git_ops import GitError, RepoContext
from mori.tools import ToolExecutor
from tests.conftest import make_ui


def test_normal_branch_full_lifecycle(git_repo: RepoContext) -> None:
    # 1. Create branch via L1 gate
    ui, _ = make_ui(["y"])
    executor = ToolExecutor(git_repo, ui)
    res = executor.execute("create_branch", {"branch_name": "feat/chinese"})
    assert res["branch"] == "feat/chinese"

    # 2. Dirty workspace blocks switching branch
    cn_file = git_repo.root_dir / "中文说明.txt"
    cn_file.write_text("第一行内容\n", encoding="utf-8")
    with pytest.raises(GitError, match="未提交"):
        git_ops.switch_branch(git_repo, "main")

    # 3. Mixed staging (one staged, one unstaged): choose [s] staged-only first
    extra_file = git_repo.root_dir / "草稿.txt"
    extra_file.write_text("暂不提交\n", encoding="utf-8")
    git_ops.run_git(["add", "中文说明.txt"], cwd=git_repo.root_dir, check=True)

    ui_partial, _ = make_ui(["s"])
    exec_partial = ToolExecutor(git_repo, ui_partial)
    c1 = exec_partial.execute("commit_changes", {"message": "feat: 新增中文说明文档"})
    assert c1["staged_only"] is True
    assert c1["is_clean"] is False  # 草稿.txt is still untracked

    # Commit the remaining file with [y]
    ui_all, _ = make_ui(["y"])
    exec_all = ToolExecutor(git_repo, ui_all)
    c2 = exec_all.execute("commit_changes", {"message": "chore: 补充草稿文件"})
    assert c2["staged_only"] is False
    assert c2["is_clean"] is True

    # Verify Chinese filename & message are preserved without octal escaping
    hist = git_ops.get_recent_history(git_repo, limit=5)
    subjects = [c["subject"] for c in hist["commits"]]
    assert "feat: 新增中文说明文档" in subjects
    assert "chore: 补充草稿文件" in subjects

    # 4. Squash merge back to main via L2 gate
    ui_merge, _ = make_ui(["y"])
    exec_merge = ToolExecutor(git_repo, ui_merge)
    m_res = exec_merge.execute(
        "merge_branch_to_main",
        {"branch_name": "feat/chinese", "commit_message": "feat: 合并中文文档功能"},
    )
    assert m_res["success"] is True
    assert m_res["conflict"] is False
    assert git_ops.get_repo_status(git_repo)["branch"] == "main"

    # 5. Strictly forbid deleting main branch
    ui_del_main, _ = make_ui(["y"])
    exec_del_main = ToolExecutor(git_repo, ui_del_main)
    del_main = exec_del_main.execute("delete_branch", {"branch_name": "main"})
    assert "error" in del_main and "禁止删除主分支" in del_main["error"]

    # 6. Delete squash-merged branch: -d rejected -> in-place second L2 confirmation -> -D succeeds
    # First test declining the second confirmation ("y" for -d, "n" for -D)
    ui_del_decline, _ = make_ui(["y", "n"])
    exec_del_decline = ToolExecutor(git_repo, ui_del_decline)
    del_decline = exec_del_decline.execute("delete_branch", {"branch_name": "feat/chinese"})
    assert del_decline.get("cancelled") is True

    # Now confirm both ("y" for -d, "y" for -D)
    ui_del_force, _ = make_ui(["y", "y"])
    exec_del_force = ToolExecutor(git_repo, ui_del_force)
    del_ok = exec_del_force.execute("delete_branch", {"branch_name": "feat/chinese"})
    assert del_ok["deleted"] is True
    assert del_ok["force"] is True


def test_switch_branch_occupied_by_worktree_returns_friendly_path(git_repo: RepoContext) -> None:
    wt = git_ops.create_worktree(git_repo, "feat/wt-occupied")
    wt_path = wt["path"]

    with pytest.raises(GitError) as exc_info:
        git_ops.switch_branch(git_repo, "feat/wt-occupied")

    assert wt_path in str(exc_info.value)
    assert "Worktree" in str(exc_info.value)
