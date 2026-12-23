"""Pure deterministic Git operations for mori (no AI logic)."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LOCKFILE_NAMES: frozenset[str] = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "uv.lock",
        "poetry.lock",
        "Cargo.lock",
        "Pipfile.lock",
        "composer.lock",
        "Gemfile.lock",
        "go.sum",
        "bun.lockb",
        "bun.lock",
    }
)

ENV_COPY_ALLOWLIST: tuple[str, ...] = (".env", ".env.local")

WINDOWS_LOCK_PATTERNS: tuple[str, ...] = (
    "permission denied",
    "being used by another process",
    "access is denied",
    "failed to delete",
    "cannot unlink",
    "directory not empty",
    "resource temporarily unavailable",
)


class GitError(Exception):
    """Raised when a Git command or precondition fails."""

    def __init__(self, message: str, stderr: str = "", returncode: int = 1) -> None:
        super().__init__(message)
        self.stderr = stderr
        self.returncode = returncode


class BranchNotMergedError(GitError):
    """Raised when `git branch -d` rejects a branch (e.g. after squash merge)."""

    def __init__(self, branch_name: str, stderr: str = "") -> None:
        super().__init__(
            f"分支 `{branch_name}` 尚未常规合并（可能是 Squash Merge 导致），安全删除 `-d` 被拒绝。",
            stderr=stderr,
            returncode=1,
        )
        self.branch_name = branch_name


@dataclass(frozen=True)
class RepoContext:
    """Resolved Git repository context for a mori session."""

    cwd: Path
    root_dir: Path
    main_branch: str
    has_commits: bool


def run_git(
    args: list[str],
    cwd: Path | str,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run a git command with UTF-8 encoding and core.quotepath=false."""
    cmd = ["git", "-c", "core.quotepath=false", *args]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except PermissionError as exc:
        raise GitError(
            f"无法操作目录（文件可能被其他程序占用，如编辑器、终端或文件资源管理器），请关闭占用窗口后重试：{exc}"
        ) from exc
    except OSError as exc:
        raise GitError(f"执行 git 命令失败：{exc}") from exc

    if check and proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        raise GitError(err or f"git {' '.join(args)} failed", stderr=err, returncode=proc.returncode)
    return proc


def is_git_repo(cwd: Path | str) -> bool:
    """Return True if cwd is inside a Git working tree."""
    proc = run_git(["rev-parse", "--is-inside-work-tree"], cwd=cwd, check=False)
    return proc.returncode == 0 and proc.stdout.strip().lower() == "true"


def init_git_repo(cwd: Path | str) -> None:
    """Initialize a new Git repository in cwd."""
    run_git(["init"], cwd=cwd, check=True)


def _has_commits(cwd: Path) -> bool:
    proc = run_git(["rev-parse", "--verify", "HEAD"], cwd=cwd, check=False)
    return proc.returncode == 0


def _detect_root_dir(cwd: Path) -> Path:
    """Resolve the main repository root directory, even when launched inside a worktree."""
    common_proc = run_git(["rev-parse", "--git-common-dir"], cwd=cwd, check=True)
    common_raw = common_proc.stdout.strip()
    common_path = Path(common_raw)
    if not common_path.is_absolute():
        common_path = (cwd / common_path).resolve()
    else:
        common_path = common_path.resolve()

    if common_path.name == ".git":
        return common_path.parent

    top_proc = run_git(["rev-parse", "--show-toplevel"], cwd=cwd, check=True)
    return Path(top_proc.stdout.strip()).resolve()


def _detect_main_branch(root_dir: Path, has_commits: bool) -> str:
    """Detect the repository's main branch (compatible with main / master)."""
    for candidate in ("main", "master"):
        proc = run_git(["show-ref", "--verify", f"refs/heads/{candidate}"], cwd=root_dir, check=False)
        if proc.returncode == 0:
            return candidate

    sym_proc = run_git(["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=root_dir, check=False)
    if sym_proc.returncode == 0 and sym_proc.stdout.strip():
        ref = sym_proc.stdout.strip()
        if "/" in ref:
            return ref.split("/", 1)[1]
        return ref

    if not has_commits:
        head_proc = run_git(["symbolic-ref", "--short", "HEAD"], cwd=root_dir, check=False)
        if head_proc.returncode == 0 and head_proc.stdout.strip():
            return head_proc.stdout.strip()
        return "main"

    cur_proc = run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=root_dir, check=False)
    if cur_proc.returncode == 0 and cur_proc.stdout.strip() and cur_proc.stdout.strip() != "HEAD":
        return cur_proc.stdout.strip()
    return "main"


def detect_repo_context(cwd: Path | str) -> RepoContext:
    """Detect root_dir, main_branch, and commit status starting from cwd."""
    cwd_path = Path(cwd).resolve()
    if not is_git_repo(cwd_path):
        raise GitError(f"当前目录不是 Git 仓库：{cwd_path}")
    root_dir = _detect_root_dir(cwd_path)
    has_commits = _has_commits(root_dir)
    main_branch = _detect_main_branch(root_dir, has_commits)
    return RepoContext(
        cwd=cwd_path,
        root_dir=root_dir,
        main_branch=main_branch,
        has_commits=has_commits,
    )


def _resolve_target_path(ctx: RepoContext, path: str | Path | None) -> Path:
    if path is None or str(path).strip() == "":
        return ctx.cwd
    p = Path(path)
    if not p.is_absolute():
        p = (ctx.cwd / p).resolve()
    else:
        p = p.resolve()
    return p


def _current_branch(target: Path) -> str:
    proc = run_git(["symbolic-ref", "--short", "HEAD"], cwd=target, check=False)
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip()
    proc2 = run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=target, check=False)
    if proc2.returncode == 0 and proc2.stdout.strip():
        return proc2.stdout.strip()
    return "HEAD"


def _parse_porcelain_status(target: Path) -> tuple[list[str], list[str], list[str]]:
    """Return (staged, unstaged, untracked) file lists."""
    proc = run_git(["status", "--porcelain=v1"], cwd=target, check=True)
    staged: list[str] = []
    unstaged: list[str] = []
    untracked: list[str] = []

    for line in proc.stdout.splitlines():
        if len(line) < 3:
            continue
        x = line[0]
        y = line[1]
        filepath = line[3:]
        if x == "?" and y == "?":
            untracked.append(filepath)
        else:
            if x not in (" ", "?"):
                staged.append(filepath)
            if y not in (" ", "?"):
                unstaged.append(filepath)
    return staged, unstaged, untracked


def get_repo_status(ctx: RepoContext, path: str | Path | None = None) -> dict[str, Any]:
    """L0: Return branch, cleanliness, staged/unstaged/untracked files, and ahead/behind."""
    target = _resolve_target_path(ctx, path)
    has_commits = _has_commits(target)
    branch = _current_branch(target)
    staged, unstaged, untracked = _parse_porcelain_status(target)
    is_clean = not (staged or unstaged or untracked)

    ahead = 0
    behind = 0
    has_upstream = False
    if has_commits:
        up_proc = run_git(
            ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
            cwd=target,
            check=False,
        )
        if up_proc.returncode == 0 and up_proc.stdout.strip():
            has_upstream = True
            ab_proc = run_git(
                ["rev-list", "--left-right", "--count", "@{u}...HEAD"],
                cwd=target,
                check=False,
            )
            if ab_proc.returncode == 0 and ab_proc.stdout.strip():
                parts = ab_proc.stdout.strip().split()
                if len(parts) == 2:
                    behind = int(parts[0])
                    ahead = int(parts[1])

    result: dict[str, Any] = {
        "path": str(target),
        "branch": branch,
        "is_clean": is_clean,
        "has_commits": has_commits,
        "staged": staged,
        "unstaged": unstaged,
        "untracked": untracked,
        "has_upstream": has_upstream,
        "ahead": ahead,
        "behind": behind,
    }
    if not has_commits:
        result["note"] = "当前仓库尚未有任何初始提交（0 commits）。"
    return result


def list_worktrees(ctx: RepoContext) -> list[dict[str, Any]]:
    """L0: List all worktrees with path, branch, and cleanliness."""
    proc = run_git(["worktree", "list", "--porcelain"], cwd=ctx.root_dir, check=True)
    worktrees: list[dict[str, Any]] = []
    current: dict[str, Any] = {}

    def _flush() -> None:
        if not current:
            return
        wt_path = Path(current["path"]).resolve()
        is_bare = current.get("bare", False)
        is_clean = True
        if not is_bare and wt_path.exists():
            s, u, un = _parse_porcelain_status(wt_path)
            is_clean = not (s or u or un)
        branch_ref = current.get("branch", "")
        if branch_ref.startswith("refs/heads/"):
            branch_name = branch_ref[len("refs/heads/") :]
        elif current.get("detached"):
            branch_name = "(detached)"
        else:
            branch_name = _current_branch(wt_path) if wt_path.exists() and not is_bare else "(unknown)"

        worktrees.append(
            {
                "path": str(wt_path),
                "branch": branch_name,
                "is_clean": is_clean,
                "is_main": wt_path == ctx.root_dir,
                "detached": bool(current.get("detached", False)),
            }
        )

    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            _flush()
            current = {}
            continue
        if line.startswith("worktree "):
            current["path"] = line[len("worktree ") :]
        elif line.startswith("branch "):
            current["branch"] = line[len("branch ") :]
        elif line == "bare":
            current["bare"] = True
        elif line == "detached":
            current["detached"] = True
    _flush()
    return worktrees


def _is_lockfile(filepath: str) -> bool:
    return Path(filepath).name in LOCKFILE_NAMES


def _filter_diff_text(diff_text: str) -> tuple[str, list[str]]:
    """Filter out lockfiles and binary file hunks from unified diff text."""
    if not diff_text:
        return "", []
    kept_blocks: list[str] = []
    filtered_files: list[str] = []

    blocks = diff_text.split("\ndiff --git ")
    for idx, block in enumerate(blocks):
        if idx > 0:
            block = "diff --git " + block
        first_line = block.splitlines()[0] if block.splitlines() else ""
        # Extract b/<path>
        filepath = ""
        if " b/" in first_line:
            filepath = first_line.rsplit(" b/", 1)[-1].strip().strip('"')
        if filepath and _is_lockfile(filepath):
            filtered_files.append(filepath)
            continue
        if "Binary files " in block or "GIT binary patch" in block:
            if filepath:
                filtered_files.append(f"{filepath} (binary)")
            continue
        kept_blocks.append(block)

    return "\n".join(kept_blocks).strip(), filtered_files


def get_diff_summary(
    ctx: RepoContext,
    path: str | Path | None = None,
    max_chars: int = 4000,
) -> dict[str, Any]:
    """L0: Return diff --stat, untracked files, and filtered diff truncated to 4000 chars."""
    target = _resolve_target_path(ctx, path)
    has_commits = _has_commits(target)
    _, _, untracked = _parse_porcelain_status(target)

    stat_parts: list[str] = []
    diff_parts: list[str] = []

    if has_commits:
        stat_staged = run_git(["diff", "--cached", "--stat"], cwd=target, check=False).stdout.strip()
        stat_unstaged = run_git(["diff", "--stat"], cwd=target, check=False).stdout.strip()
        if stat_staged:
            stat_parts.append("[已暂存]\n" + stat_staged)
        if stat_unstaged:
            stat_parts.append("[未暂存]\n" + stat_unstaged)

        d_staged = run_git(["diff", "--cached"], cwd=target, check=False).stdout
        d_unstaged = run_git(["diff"], cwd=target, check=False).stdout
        if d_staged.strip():
            diff_parts.append(d_staged)
        if d_unstaged.strip():
            diff_parts.append(d_unstaged)
    else:
        stat_staged = run_git(["diff", "--cached", "--stat"], cwd=target, check=False).stdout.strip()
        if stat_staged:
            stat_parts.append("[已暂存]\n" + stat_staged)
        d_staged = run_git(["diff", "--cached"], cwd=target, check=False).stdout
        if d_staged.strip():
            diff_parts.append(d_staged)

    raw_diff = "\n".join(diff_parts)
    filtered_diff, filtered_files = _filter_diff_text(raw_diff)

    truncated = False
    if len(filtered_diff) > max_chars:
        suffix = f"\n... [diff 已截断，原始长度 {len(filtered_diff)} 字符，上限 {max_chars} 字符]"
        cut = max(0, max_chars - len(suffix))
        filtered_diff = filtered_diff[:cut] + suffix
        truncated = True

    return {
        "path": str(target),
        "has_commits": has_commits,
        "stat": "\n\n".join(stat_parts),
        "untracked_files": untracked,
        "filtered_files": filtered_files,
        "diff": filtered_diff,
        "truncated": truncated,
    }


def get_project_tree(ctx: RepoContext, max_entries: int = 200) -> dict[str, Any]:
    """L0: Return a compact directory skeleton based on `git ls-files`."""
    proc = run_git(["ls-files"], cwd=ctx.cwd, check=False)
    files = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    total = len(files)
    truncated = total > max_entries
    shown = files[:max_entries]

    tree: dict[str, Any] = {}
    for f in shown:
        parts = f.split("/")
        node = tree
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = None

    lines: list[str] = []

    def _render(node: dict[str, Any], prefix: str = "") -> None:
        items = sorted(node.items(), key=lambda kv: (kv[1] is None, kv[0]))
        for idx, (name, child) in enumerate(items):
            is_last = idx == len(items) - 1
            connector = "└─ " if is_last else "├─ "
            if child is None:
                lines.append(f"{prefix}{connector}{name}")
            else:
                lines.append(f"{prefix}{connector}{name}/")
                ext = "   " if is_last else "│  "
                _render(child, prefix + ext)

    _render(tree)
    return {
        "root": str(ctx.cwd),
        "total_tracked_files": total,
        "truncated": truncated,
        "tree": "\n".join(lines) if lines else "(暂无已追踪文件)",
    }


def get_recent_history(ctx: RepoContext, limit: int = 15) -> dict[str, Any]:
    """L0: Return recent commits and local/remote branches (handles 0 commits)."""
    has_commits = _has_commits(ctx.cwd)
    commits: list[dict[str, str]] = []
    if has_commits:
        proc = run_git(
            ["log", f"-n{limit}", "--pretty=format:%h%x1f%ad%x1f%an%x1f%s", "--date=short"],
            cwd=ctx.cwd,
            check=False,
        )
        for line in proc.stdout.splitlines():
            parts = line.split("\x1f")
            if len(parts) == 4:
                commits.append(
                    {"hash": parts[0], "date": parts[1], "author": parts[2], "subject": parts[3]}
                )

    local_proc = run_git(["branch", "--format=%(refname:short)"], cwd=ctx.root_dir, check=False)
    local_branches = [b.strip() for b in local_proc.stdout.splitlines() if b.strip()]

    remote_proc = run_git(["branch", "-r", "--format=%(refname:short)"], cwd=ctx.root_dir, check=False)
    remote_branches = [b.strip() for b in remote_proc.stdout.splitlines() if b.strip()]

    result: dict[str, Any] = {
        "has_commits": has_commits,
        "commits": commits,
        "local_branches": local_branches,
        "remote_branches": remote_branches,
    }
    if not has_commits:
        result["note"] = "当前仓库尚未有任何初始提交（0 commits）。"
    return result


def _branch_exists_locally(root_dir: Path, branch_name: str) -> bool:
    proc = run_git(["show-ref", "--verify", f"refs/heads/{branch_name}"], cwd=root_dir, check=False)
    return proc.returncode == 0


def _find_worktree_for_branch(ctx: RepoContext, branch_name: str) -> dict[str, Any] | None:
    for wt in list_worktrees(ctx):
        if wt["branch"] == branch_name:
            return wt
    return None


def _require_clean(target: Path, label: str = "当前工作区") -> None:
    s, u, un = _parse_porcelain_status(target)
    if s or u or un:
        raise GitError(f"{label}存在未提交的改动（{target}），请先提交或清理后再操作。")


def create_branch(
    ctx: RepoContext,
    branch_name: str,
    from_branch: str | None = None,
) -> dict[str, Any]:
    """L1: Create and switch to a new branch in cwd after verifying clean workspace."""
    branch_name = branch_name.strip()
    if not branch_name:
        raise GitError("分支名不能为空。")
    _require_clean(ctx.cwd, "当前工作区")

    if _branch_exists_locally(ctx.root_dir, branch_name):
        raise GitError(f"分支 `{branch_name}` 已存在。")

    base = from_branch or ctx.main_branch
    if _has_commits(ctx.cwd):
        run_git(["checkout", "-b", branch_name, base], cwd=ctx.cwd, check=True)
    else:
        run_git(["checkout", "-b", branch_name], cwd=ctx.cwd, check=True)

    return {
        "branch": branch_name,
        "from_branch": base,
        "path": str(ctx.cwd),
    }


def switch_branch(ctx: RepoContext, branch_name: str) -> dict[str, Any]:
    """L1: Switch branch in cwd; if occupied by another worktree, return friendly path hint."""
    branch_name = branch_name.strip()
    if not branch_name:
        raise GitError("分支名不能为空。")
    _require_clean(ctx.cwd, "当前工作区")

    occupying = _find_worktree_for_branch(ctx, branch_name)
    if occupying and Path(occupying["path"]).resolve() != ctx.cwd.resolve():
        raise GitError(
            f"分支 `{branch_name}` 当前已被 Worktree 占用，无法在当前目录切换。"
            f"请直接前往该 Worktree 目录工作：{occupying['path']}"
        )

    run_git(["checkout", branch_name], cwd=ctx.cwd, check=True)
    return {"branch": branch_name, "path": str(ctx.cwd)}


def delete_branch(ctx: RepoContext, branch_name: str, force: bool = False) -> dict[str, Any]:
    """L2: Delete a local branch (forbids main/master). Raises BranchNotMergedError on -d rejection."""
    branch_name = branch_name.strip()
    if branch_name in ("main", "master", ctx.main_branch):
        raise GitError(f"禁止删除主分支 `{branch_name}`。")

    if not _branch_exists_locally(ctx.root_dir, branch_name):
        raise GitError(f"本地分支 `{branch_name}` 不存在。")

    flag = "-D" if force else "-d"
    proc = run_git(["branch", flag, branch_name], cwd=ctx.root_dir, check=False)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        if not force and ("not fully merged" in err.lower() or "未完全合并" in err):
            raise BranchNotMergedError(branch_name, stderr=err)
        raise GitError(err or f"删除分支 `{branch_name}` 失败。", stderr=err, returncode=proc.returncode)

    return {"branch": branch_name, "force": force, "deleted": True}


def create_worktree(ctx: RepoContext, branch_name: str) -> dict[str, Any]:
    """L1: Create a worktree at ../<repo_name>-<safe_name> and copy only .env / .env.local."""
    branch_name = branch_name.strip()
    if not branch_name:
        raise GitError("分支名不能为空。")

    safe_name = branch_name.replace("/", "-").replace("\\", "-")
    target_dir = (ctx.root_dir.parent / f"{ctx.root_dir.name}-{safe_name}").resolve()
    if target_dir.exists():
        raise GitError(f"目标 Worktree 目录已存在，已拦截：{target_dir}")

    if _branch_exists_locally(ctx.root_dir, branch_name):
        occupying = _find_worktree_for_branch(ctx, branch_name)
        if occupying:
            raise GitError(
                f"分支 `{branch_name}` 已被 Worktree 占用：{occupying['path']}"
            )
        run_git(["worktree", "add", str(target_dir), branch_name], cwd=ctx.root_dir, check=True)
    else:
        run_git(
            ["worktree", "add", "-b", branch_name, str(target_dir), ctx.main_branch],
            cwd=ctx.root_dir,
            check=True,
        )

    copied_env: list[str] = []
    for env_name in ENV_COPY_ALLOWLIST:
        src = ctx.root_dir / env_name
        dst = target_dir / env_name
        if src.is_file() and not dst.exists():
            shutil.copy2(src, dst)
            copied_env.append(env_name)

    return {
        "branch": branch_name,
        "path": str(target_dir),
        "copied_env_files": copied_env,
    }


def _is_windows_lock_error(text: str) -> bool:
    low = text.lower()
    return any(pat in low for pat in WINDOWS_LOCK_PATTERNS)


def remove_worktree(
    ctx: RepoContext,
    branch_name: str,
    force_delete_branch: bool = False,
) -> dict[str, Any]:
    """L2: Safely remove a clean worktree (never --force) and delete its branch."""
    branch_name = branch_name.strip()
    if branch_name in ("main", "master", ctx.main_branch):
        raise GitError(f"禁止移除主分支 `{branch_name}` 对应的主仓库。")

    wt = _find_worktree_for_branch(ctx, branch_name)
    if wt is None:
        raise GitError(f"未找到分支 `{branch_name}` 对应的 Worktree。")
    if wt["is_main"]:
        raise GitError("禁止移除主仓库目录。")
    if not wt["is_clean"]:
        raise GitError(
            f"Worktree `{wt['path']}` 存在未保存的改动，默认禁止强删。请先提交或清理改动后再移除。"
        )

    try:
        proc = run_git(["worktree", "remove", wt["path"]], cwd=ctx.root_dir, check=False)
    except (GitError, PermissionError, OSError) as exc:
        if isinstance(exc, PermissionError) or _is_windows_lock_error(str(exc)):
            raise GitError(
                f"移除 Worktree `{wt['path']}` 失败：目录或文件正被占用（例如编辑器、终端或资源管理器窗口）。"
                "请关闭占用该目录的所有窗口后重试。"
            ) from exc
        raise GitError(str(exc)) from exc

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        if _is_windows_lock_error(err):
            raise GitError(
                f"移除 Worktree `{wt['path']}` 失败：目录或文件正被占用（例如编辑器、终端或资源管理器窗口）。"
                "请关闭占用该目录的所有窗口后重试。",
                stderr=err,
                returncode=proc.returncode,
            )
        raise GitError(err or f"移除 Worktree `{wt['path']}` 失败。", stderr=err, returncode=proc.returncode)

    # Worktree directory removed; now delete branch
    delete_branch(ctx, branch_name, force=force_delete_branch)
    return {
        "branch": branch_name,
        "removed_path": wt["path"],
        "branch_deleted": True,
        "force_delete_branch": force_delete_branch,
    }


def commit_changes(
    ctx: RepoContext,
    path: str | Path | None = None,
    message: str = "",
    staged_only: bool = False,
) -> dict[str, Any]:
    """L1: Stage (all or staged_only) and commit changes in target path."""
    target = _resolve_target_path(ctx, path)
    message = message.strip()
    if not message:
        raise GitError("提交备注不能为空。")

    if not staged_only:
        run_git(["add", "-A"], cwd=target, check=True)

    run_git(["commit", "-m", message], cwd=target, check=True)
    short_hash = run_git(["rev-parse", "--short", "HEAD"], cwd=target, check=True).stdout.strip()
    branch = _current_branch(target)
    s, u, un = _parse_porcelain_status(target)
    return {
        "hash": short_hash,
        "branch": branch,
        "message": message,
        "is_clean": not (s or u or un),
        "path": str(target),
        "staged_only": staged_only,
    }


def merge_branch_to_main(
    ctx: RepoContext,
    branch_name: str,
    commit_message: str,
) -> dict[str, Any]:
    """L2: Squash-merge branch_name into main_branch in root_dir; auto reset --merge on conflict."""
    branch_name = branch_name.strip()
    commit_message = commit_message.strip()
    if not branch_name:
        raise GitError("源分支名不能为空。")
    if not commit_message:
        raise GitError("合并提交备注不能为空。")
    if branch_name == ctx.main_branch:
        raise GitError(f"不能将主分支 `{ctx.main_branch}` 合并到自身。")
    if not _branch_exists_locally(ctx.root_dir, branch_name):
        raise GitError(f"分支 `{branch_name}` 不存在。")

    # Pre-check main repo is clean
    _require_clean(ctx.root_dir, "主仓库工作区")

    # Pre-check source worktree (if any) is clean
    source_wt = _find_worktree_for_branch(ctx, branch_name)
    if source_wt and not source_wt["is_clean"]:
        raise GitError(
            f"源分支 `{branch_name}` 对应的 Worktree（{source_wt['path']}）存在未提交改动，请先提交后再合并。"
        )
    if ctx.cwd.resolve() != ctx.root_dir.resolve():
        _require_clean(ctx.cwd, "当前目录工作区")

    # Switch root_dir to main_branch if needed
    root_branch = _current_branch(ctx.root_dir)
    if root_branch != ctx.main_branch:
        run_git(["checkout", ctx.main_branch], cwd=ctx.root_dir, check=True)

    merge_proc = run_git(["merge", "--squash", branch_name], cwd=ctx.root_dir, check=False)
    if merge_proc.returncode != 0:
        # Collect conflict files before resetting
        conflict_proc = run_git(
            ["diff", "--name-only", "--diff-filter=U"],
            cwd=ctx.root_dir,
            check=False,
        )
        conflict_files = [f.strip() for f in conflict_proc.stdout.splitlines() if f.strip()]
        # Always restore clean state via `git reset --merge` (never `git merge --abort` for squash)
        run_git(["reset", "--merge"], cwd=ctx.root_dir, check=False)
        return {
            "success": False,
            "conflict": True,
            "conflict_files": conflict_files,
            "main_branch": ctx.main_branch,
            "source_branch": branch_name,
            "message": f"合并 `{branch_name}` 到 `{ctx.main_branch}` 时发生冲突，已自动执行 `git reset --merge` 恢复干净现场。",
        }

    # Check if there is anything to commit after squash
    s, _, _ = _parse_porcelain_status(ctx.root_dir)
    if not s:
        return {
            "success": True,
            "conflict": False,
            "nothing_to_commit": True,
            "main_branch": ctx.main_branch,
            "source_branch": branch_name,
            "source_worktree": source_wt["path"] if source_wt and not source_wt["is_main"] else None,
            "message": f"分支 `{branch_name}` 与 `{ctx.main_branch}` 无新的代码差异，无需重复提交。",
        }

    run_git(["commit", "-m", commit_message], cwd=ctx.root_dir, check=True)
    short_hash = run_git(["rev-parse", "--short", "HEAD"], cwd=ctx.root_dir, check=True).stdout.strip()
    return {
        "success": True,
        "conflict": False,
        "hash": short_hash,
        "main_branch": ctx.main_branch,
        "source_branch": branch_name,
        "source_worktree": source_wt["path"] if source_wt and not source_wt["is_main"] else None,
        "commit_message": commit_message,
        "message": f"已将 `{branch_name}` Squash 合并到 `{ctx.main_branch}`（{short_hash}）。",
    }


def sync_remote(
    ctx: RepoContext,
    path: str | Path | None = None,
    action: str = "pull",
) -> dict[str, Any]:
    """L2: Sync with remote using `pull --ff-only` or normal `push` (force strictly forbidden)."""
    action_clean = action.strip().lower()
    if action_clean not in ("pull", "push"):
        raise GitError(f"不支持的同步操作 `{action}`，仅允许 `pull` 或 `push`（严禁任何 force 操作）。")

    target = _resolve_target_path(ctx, path)
    branch = _current_branch(target)

    if action_clean == "pull":
        proc = run_git(["pull", "--ff-only"], cwd=target, check=False)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()
            low = err.lower()
            if (
                "not possible to fast-forward" in low
                or "diverging branches" in low
                or "need to specify how to reconcile" in low
                or "non-fast-forward" in low
            ):
                return {
                    "success": False,
                    "diverged": True,
                    "action": "pull",
                    "branch": branch,
                    "path": str(target),
                    "message": (
                        f"分支 `{branch}` 与远程分支已发生分叉，无法 fast-forward 拉取。"
                        "为保证安全，mori 不会强行合并或覆盖，请交给编程 AI 或手动处理分叉。"
                    ),
                    "detail": err,
                }
            raise GitError(err or "pull 失败。", stderr=err, returncode=proc.returncode)
        return {
            "success": True,
            "diverged": False,
            "action": "pull",
            "branch": branch,
            "path": str(target),
            "output": (proc.stdout or proc.stderr).strip(),
        }

    # action == "push"
    up_proc = run_git(
        ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
        cwd=target,
        check=False,
    )
    if up_proc.returncode != 0 or not up_proc.stdout.strip():
        proc = run_git(["push", "-u", "origin", branch], cwd=target, check=True)
        set_upstream = True
    else:
        proc = run_git(["push"], cwd=target, check=True)
        set_upstream = False

    return {
        "success": True,
        "action": "push",
        "branch": branch,
        "path": str(target),
        "set_upstream": set_upstream,
        "output": (proc.stdout or proc.stderr).strip(),
    }


def update_gitignore(
    ctx: RepoContext,
    rules: list[str],
    path: str | Path | None = None,
) -> dict[str, Any]:
    """L1: Create or append deduplicated rules to .gitignore in target directory (strictly .gitignore only)."""
    target_dir = _resolve_target_path(ctx, path)
    gitignore_path = target_dir / ".gitignore"

    cleaned_rules = [r.strip() for r in rules if isinstance(r, str) and r.strip()]
    if not cleaned_rules:
        raise GitError("规则列表不能为空。")

    created = not gitignore_path.exists()
    existing_lines: list[str] = []
    if not created:
        existing_lines = gitignore_path.read_text(encoding="utf-8", errors="replace").splitlines()

    existing_set = {line.strip() for line in existing_lines if line.strip()}
    added_rules: list[str] = []
    for rule in cleaned_rules:
        if rule not in existing_set:
            existing_set.add(rule)
            added_rules.append(rule)

    if added_rules:
        new_lines = list(existing_lines)
        if new_lines and new_lines[-1].strip() != "":
            new_lines.append("")
        new_lines.extend(added_rules)
        gitignore_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    return {
        "path": str(gitignore_path),
        "created": created,
        "added_rules": added_rules,
        "skipped_duplicates": len(cleaned_rules) - len(added_rules),
    }
