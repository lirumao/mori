"""13 whitelisted Git & Worktree tool schemas, risk levels, and approval gates."""

from __future__ import annotations

import json
from typing import Any

from mori import git_ops
from mori.git_ops import BranchNotMergedError, GitError, RepoContext
from mori.ui import MoriUI

TOOL_RISK: dict[str, str] = {
    # L0 read-only
    "get_repo_status": "L0",
    "list_worktrees": "L0",
    "get_diff_summary": "L0",
    "get_project_tree": "L0",
    "get_recent_history": "L0",
    # L1 write (reversible / local)
    "create_branch": "L1",
    "switch_branch": "L1",
    "create_worktree": "L1",
    "commit_changes": "L1",
    "update_gitignore": "L1",
    # L2 write (destructive / merge / remote)
    "delete_branch": "L2",
    "remove_worktree": "L2",
    "merge_branch_to_main": "L2",
    "sync_remote": "L2",
}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_repo_status",
            "description": "获取指定目录（默认当前启动目录）的 Git 状态：分支名、是否干净、已暂存/未暂存/未追踪文件清单、领先或落后远程数。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": ["string", "null"],
                        "description": "目标目录路径，省略或 null 表示当前目录。",
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_worktrees",
            "description": "列出当前仓库所有 Worktree 的绝对路径、分支名及各自工作区是否干净。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_diff_summary",
            "description": "获取 git diff --stat、新增未追踪文件名及过滤锁文件/二进制后的精简 diff（4000 字符上限）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": ["string", "null"],
                        "description": "目标目录路径，省略或 null 表示当前目录。",
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_project_tree",
            "description": "基于 git ls-files 返回精简项目目录骨架（不含源码正文）。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_recent_history",
            "description": "返回最近提交记录及本地/远程分支列表。",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "返回的提交数量上限，默认 15。",
                        "default": 15,
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_branch",
            "description": "[L1] 在当前目录从基准分支（默认主分支）创建并切换新分支，需工作区干净。",
            "parameters": {
                "type": "object",
                "properties": {
                    "branch_name": {"type": "string", "description": "新分支名"},
                    "from_branch": {
                        "type": ["string", "null"],
                        "description": "基准分支名，省略则默认主分支。",
                    },
                },
                "required": ["branch_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "switch_branch",
            "description": "[L1] 在当前目录切换分支，需工作区干净；若目标分支被 Worktree 占用则返回路径提示。",
            "parameters": {
                "type": "object",
                "properties": {
                    "branch_name": {"type": "string", "description": "目标分支名"}
                },
                "required": ["branch_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_branch",
            "description": "[L2] 删除本地分支（严禁删除主分支）。优先 -d，若因 Squash Merge 被拒则闸门内二次确认 -D。",
            "parameters": {
                "type": "object",
                "properties": {
                    "branch_name": {"type": "string", "description": "要删除的本地分支名"}
                },
                "required": ["branch_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_worktree",
            "description": "[L1] 在主仓库同级目录创建 Worktree（../<repo>-<safe_name>），并严格仅拷贝 .env 和 .env.local。",
            "parameters": {
                "type": "object",
                "properties": {
                    "branch_name": {"type": "string", "description": "Worktree 对应的分支名"}
                },
                "required": ["branch_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_worktree",
            "description": "[L2] 安全移除干净的 Worktree 目录并清理对应分支（禁止 --force 强删未保存改动）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "branch_name": {"type": "string", "description": "要移除的 Worktree 对应分支名"}
                },
                "required": ["branch_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "commit_changes",
            "description": "[L1] 提交指定目录（默认当前目录）的改动。提交前需先检查 status 和 diff。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": ["string", "null"],
                        "description": "目标目录路径，省略或 null 表示当前目录。",
                    },
                    "message": {
                        "type": "string",
                        "description": "提交备注，格式为 `类型: 中文说明`（≤25字）。",
                    },
                },
                "required": ["message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "merge_branch_to_main",
            "description": "[L2] 将指定分支 Squash 合并回主分支并提交；遇冲突自动 git reset --merge 恢复干净现场。",
            "parameters": {
                "type": "object",
                "properties": {
                    "branch_name": {"type": "string", "description": "源分支名"},
                    "commit_message": {"type": "string", "description": "合并到主分支的提交备注"},
                },
                "required": ["branch_name", "commit_message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "sync_remote",
            "description": "[L2] 与远程同步，仅允许 pull（优先 --ff-only）或普通 push（严禁 force）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": ["string", "null"],
                        "description": "目标目录路径，省略或 null 表示当前目录。",
                    },
                    "action": {
                        "type": "string",
                        "enum": ["pull", "push"],
                        "description": "同步方向：pull 或 push。",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_gitignore",
            "description": "[L1] 智能新建或向 .gitignore 追加忽略规则（自动去重，仅限操作 .gitignore 文件）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "rules": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "要写入或追加的 .gitignore 规则列表，如 ['__pycache__/', '.env', 'node_modules/']。",
                    },
                    "path": {
                        "type": ["string", "null"],
                        "description": "目标目录路径，省略或 null 表示当前目录。",
                    },
                },
                "required": ["rules"],
            },
        },
    },
]


def _confirm_squash_force_delete(ui: MoriUI, branch_name: str) -> bool:
    """In-place second L2 confirmation when `-d` is rejected after a Squash Merge."""
    ans = ui.confirm_block(
        level="L2",
        title=f"二次确认：强制删除分支 `{branch_name}` (-D)",
        warning="Git 判定该分支未常规合并（通常由 Squash Merge 引起）。使用 `-D` 将强制删除分支引用，未合并的提交将难以找回。",
        details=[
            ("分支名", branch_name),
            ("操作", f"git branch -D {branch_name}"),
        ],
        prompt_hint="[y] 确认强删 (-D) / [n] 取消保留分支",
    )
    return ans.lower() == "y"


class ToolExecutor:
    """Program-level whitelist & L0/L1/L2 approval gate for all 13 tools."""

    def __init__(self, ctx: RepoContext, ui: MoriUI) -> None:
        self.ctx = ctx
        self.ui = ui

    def execute(self, name: str, raw_args: dict[str, Any] | str) -> dict[str, Any]:
        if name not in TOOL_RISK:
            return {"error": f"工具 `{name}` 不在白名单内，已拦截。"}

        if isinstance(raw_args, str):
            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError as exc:
                return {"error": f"工具参数 JSON 解析失败：{exc}"}
        else:
            args = dict(raw_args or {})

        risk = TOOL_RISK[name]
        try:
            if risk == "L0":
                return self._run_l0(name, args)
            if risk == "L1":
                return self._run_l1(name, args)
            return self._run_l2(name, args)
        except GitError as exc:
            self.ui.print_tool_done(name, str(exc), ok=False)
            return {"error": str(exc)}

    def _run_l0(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        with self.ui.tool_spinner(f"执行 {name}"):
            if name == "get_repo_status":
                res = git_ops.get_repo_status(self.ctx, path=args.get("path"))
                summary = f"{res['branch']} · {'干净' if res['is_clean'] else '有变动'}"
            elif name == "list_worktrees":
                wts = git_ops.list_worktrees(self.ctx)
                res = {"worktrees": wts, "count": len(wts)}
                summary = f"共 {len(wts)} 个 worktree"
            elif name == "get_diff_summary":
                res = git_ops.get_diff_summary(self.ctx, path=args.get("path"))
                summary = f"未追踪 {len(res['untracked_files'])} 项"
            elif name == "get_project_tree":
                res = git_ops.get_project_tree(self.ctx)
                summary = f"{res['total_tracked_files']} 个已追踪文件"
            elif name == "get_recent_history":
                limit = int(args.get("limit") or 15)
                res = git_ops.get_recent_history(self.ctx, limit=limit)
                summary = f"{len(res['commits'])} 条提交 / {len(res['local_branches'])} 个本地分支"
            else:
                return {"error": f"未知 L0 工具：{name}"}
        self.ui.print_tool_done(name, summary, ok=True)
        return res

    def _run_l1(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "create_branch":
            branch_name = str(args.get("branch_name", "")).strip()
            from_branch = args.get("from_branch") or self.ctx.main_branch
            choice = self.ui.confirm_block(
                level="L1",
                title="创建并切换新分支",
                details=[
                    ("新分支名", branch_name),
                    ("基准分支", str(from_branch)),
                    ("工作目录", str(self.ctx.cwd)),
                ],
                prompt_hint="[y] 确认 / [e] 修改分支名 / [n] 取消",
            )
            if choice.lower() == "e":
                branch_name = self.ui.ask_edit_value("分支名", branch_name)
                self.ui.print_info(f"已更新分支名为：{branch_name}，正在执行...")
            elif choice.lower() != "y":
                return {"cancelled": True, "message": "用户取消了创建分支。"}

            with self.ui.tool_spinner(f"创建分支 {branch_name}"):
                res = git_ops.create_branch(self.ctx, branch_name, from_branch=args.get("from_branch"))
            self.ui.print_tool_done(name, f"已切换到 {res['branch']}", ok=True)
            return res

        if name == "switch_branch":
            branch_name = str(args.get("branch_name", "")).strip()
            choice = self.ui.confirm_block(
                level="L1",
                title="切换分支",
                details=[
                    ("目标分支", branch_name),
                    ("工作目录", str(self.ctx.cwd)),
                ],
                prompt_hint="[y] 确认 / [n] 取消",
            )
            if choice.lower() != "y":
                return {"cancelled": True, "message": "用户取消了切换分支。"}

            with self.ui.tool_spinner(f"切换到 {branch_name}"):
                res = git_ops.switch_branch(self.ctx, branch_name)
            self.ui.print_tool_done(name, f"当前分支 {res['branch']}", ok=True)
            return res

        if name == "create_worktree":
            branch_name = str(args.get("branch_name", "")).strip()
            safe_name = branch_name.replace("/", "-").replace("\\", "-")
            preview_path = str((self.ctx.root_dir.parent / f"{self.ctx.root_dir.name}-{safe_name}").resolve())
            choice = self.ui.confirm_block(
                level="L1",
                title="创建 Worktree 沙盒",
                details=[
                    ("分支名", branch_name),
                    ("目标目录", preview_path),
                    ("环境拷贝", "仅 .env / .env.local（不覆盖已有文件）"),
                ],
                prompt_hint="[y] 确认 / [e] 修改分支名 / [n] 取消",
            )
            if choice.lower() == "e":
                branch_name = self.ui.ask_edit_value("分支名", branch_name)
                self.ui.print_info(f"已更新分支名为：{branch_name}，正在执行...")
            elif choice.lower() != "y":
                return {"cancelled": True, "message": "用户取消了创建 Worktree。"}

            with self.ui.tool_spinner(f"创建 Worktree ({branch_name})"):
                res = git_ops.create_worktree(self.ctx, branch_name)
            self.ui.print_tool_done(name, f"{res['path']}", ok=True)
            return res

        if name == "commit_changes":
            path = args.get("path")
            message = str(args.get("message", "")).strip()
            status = git_ops.get_repo_status(self.ctx, path=path)
            target_branch = status["branch"]
            is_main = target_branch in ("main", "master", self.ctx.main_branch)

            has_staged = bool(status["staged"])
            has_unstaged_or_untracked = bool(status["unstaged"] or status["untracked"])
            mixed_staging = has_staged and has_unstaged_or_untracked

            file_summary_parts: list[str] = []
            if status["staged"]:
                file_summary_parts.append(f"已暂存 {len(status['staged'])} 项: {', '.join(status['staged'][:5])}")
            if status["unstaged"]:
                file_summary_parts.append(f"未暂存 {len(status['unstaged'])} 项: {', '.join(status['unstaged'][:5])}")
            if status["untracked"]:
                file_summary_parts.append(f"未追踪 {len(status['untracked'])} 项: {', '.join(status['untracked'][:5])}")
            files_desc = "；".join(file_summary_parts) if file_summary_parts else "(无变动)"

            warning = f"注意：当前正在主分支 `{target_branch}` 上直接提交！" if is_main else None
            if mixed_staging:
                prompt_hint = "[y] 全部提交 / [s] 仅提交已暂存 / [e] 修改备注 / [n] 取消"
            else:
                prompt_hint = "[y] 确认提交 / [e] 修改备注 / [n] 取消"

            choice = self.ui.confirm_block(
                level="L1",
                title="提交改动",
                warning=warning,
                details=[
                    ("目标分支", target_branch),
                    ("目标目录", status["path"]),
                    ("待提交文件", files_desc),
                    ("提交备注", message),
                ],
                prompt_hint=prompt_hint,
            )

            staged_only = False
            low = choice.lower()
            if low == "e":
                message = self.ui.ask_edit_value("提交备注", message)
                self.ui.print_info(f"已更新提交备注为：{message}，正在执行...")
            elif low == "s" and mixed_staging:
                staged_only = True
            elif low != "y":
                return {"cancelled": True, "message": "用户取消了提交。"}

            with self.ui.tool_spinner("正在提交改动"):
                res = git_ops.commit_changes(
                    self.ctx,
                    path=path,
                    message=message,
                    staged_only=staged_only,
                )
            self.ui.print_tool_done(name, f"{res['hash']} · {res['branch']}", ok=True)
            return res

        if name == "update_gitignore":
            raw_rules = args.get("rules") or []
            rules = [str(r).strip() for r in raw_rules if str(r).strip()]
            path = args.get("path")
            target_dir = git_ops._resolve_target_path(self.ctx, path)
            gi_path = target_dir / ".gitignore"
            mode = "追加规则" if gi_path.exists() else "新建文件"
            preview = ", ".join(rules[:8]) + (f" 等共 {len(rules)} 条" if len(rules) > 8 else "")

            choice = self.ui.confirm_block(
                level="L1",
                title=f"更新 .gitignore（{mode}）",
                details=[
                    ("目标文件", str(gi_path)),
                    ("拟写入规则", preview or "(空)"),
                ],
                prompt_hint="[y] 确认写入 / [n] 取消",
            )
            if choice.lower() != "y":
                return {"cancelled": True, "message": "用户取消了更新 .gitignore。"}

            with self.ui.tool_spinner("正在更新 .gitignore"):
                res = git_ops.update_gitignore(self.ctx, rules=rules, path=path)
            self.ui.print_tool_done(
                name,
                f"新增 {len(res['added_rules'])} 条规则（跳过重复 {res['skipped_duplicates']} 条）",
                ok=True,
            )
            return res

        return {"error": f"未知 L1 工具：{name}"}

    def _run_l2(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "delete_branch":
            branch_name = str(args.get("branch_name", "")).strip()
            if branch_name in ("main", "master", self.ctx.main_branch):
                raise GitError(f"禁止删除主分支 `{branch_name}`。")

            choice = self.ui.confirm_block(
                level="L2",
                title="删除本地分支",
                details=[
                    ("目标分支", branch_name),
                    ("执行方式", "优先安全删除 (-d)"),
                ],
                prompt_hint="[y] 确认删除 / [n] 取消",
            )
            if choice.lower() != "y":
                return {"cancelled": True, "message": "用户取消了删除分支。"}

            try:
                with self.ui.tool_spinner(f"删除分支 {branch_name}"):
                    res = git_ops.delete_branch(self.ctx, branch_name, force=False)
                self.ui.print_tool_done(name, f"已删除 {branch_name}", ok=True)
                return res
            except BranchNotMergedError:
                if not _confirm_squash_force_delete(self.ui, branch_name):
                    return {
                        "cancelled": True,
                        "message": f"分支 `{branch_name}` 未常规合并，用户取消了 `-D` 强删，分支已保留。",
                    }
                with self.ui.tool_spinner(f"强制删除分支 {branch_name} (-D)"):
                    res = git_ops.delete_branch(self.ctx, branch_name, force=True)
                self.ui.print_tool_done(name, f"已强删 {branch_name} (-D)", ok=True)
                return res

        if name == "remove_worktree":
            branch_name = str(args.get("branch_name", "")).strip()
            choice = self.ui.confirm_block(
                level="L2",
                title="移除 Worktree 并清理分支",
                details=[
                    ("目标分支", branch_name),
                    ("安全策略", "仅允许移除干净目录（禁止 --force 强删未保存改动）"),
                ],
                prompt_hint="[y] 确认移除 / [n] 取消",
            )
            if choice.lower() != "y":
                return {"cancelled": True, "message": "用户取消了移除 Worktree。"}

            try:
                with self.ui.tool_spinner(f"移除 Worktree ({branch_name})"):
                    res = git_ops.remove_worktree(self.ctx, branch_name, force_delete_branch=False)
                self.ui.print_tool_done(name, f"已移除 {res['removed_path']}", ok=True)
                return res
            except BranchNotMergedError:
                # Worktree directory is already removed; prompt in-place second L2 confirmation for -D
                if not _confirm_squash_force_delete(self.ui, branch_name):
                    return {
                        "worktree_removed": True,
                        "branch_deleted": False,
                        "cancelled": True,
                        "message": f"Worktree 目录已移除，但分支 `{branch_name}` 未常规合并，用户取消了 `-D` 强删，分支已保留。",
                    }
                with self.ui.tool_spinner(f"强制删除分支 {branch_name} (-D)"):
                    git_ops.delete_branch(self.ctx, branch_name, force=True)
                self.ui.print_tool_done(name, f"Worktree 已移除且分支 {branch_name} 已强删 (-D)", ok=True)
                return {
                    "branch": branch_name,
                    "worktree_removed": True,
                    "branch_deleted": True,
                    "force_delete_branch": True,
                }

        if name == "merge_branch_to_main":
            branch_name = str(args.get("branch_name", "")).strip()
            commit_message = str(args.get("commit_message", "")).strip()
            choice = self.ui.confirm_block(
                level="L2",
                title=f"Squash 合并分支到 {self.ctx.main_branch}",
                details=[
                    ("源分支", branch_name),
                    ("目标主分支", self.ctx.main_branch),
                    ("合并备注", commit_message),
                    ("策略", "git merge --squash（遇冲突自动 git reset --merge 恢复）"),
                ],
                prompt_hint="[y] 确认合并 / [n] 取消",
            )
            if choice.lower() != "y":
                return {"cancelled": True, "message": "用户取消了合并。"}

            with self.ui.tool_spinner(f"正在 Squash 合并 {branch_name} -> {self.ctx.main_branch}"):
                res = git_ops.merge_branch_to_main(self.ctx, branch_name, commit_message)
            if res.get("conflict"):
                self.ui.print_tool_done(name, f"合并冲突已中止（{len(res.get('conflict_files', []))} 个文件）", ok=False)
            else:
                self.ui.print_tool_done(name, res.get("message", "合并完成"), ok=True)
            return res

        if name == "sync_remote":
            path = args.get("path")
            action = str(args.get("action", "")).strip().lower()
            if action not in ("pull", "push"):
                raise GitError(f"不支持的同步操作 `{action}`，仅允许 `pull` 或 `push`（严禁 force）。")

            choice = self.ui.confirm_block(
                level="L2",
                title=f"远程同步 ({action})",
                details=[
                    ("操作", "git pull --ff-only" if action == "pull" else "git push（无上游自动 -u，严禁 force）"),
                    ("目录", str(path or self.ctx.cwd)),
                ],
                prompt_hint="[y] 确认执行 / [n] 取消",
            )
            if choice.lower() != "y":
                return {"cancelled": True, "message": f"用户取消了 {action}。"}

            with self.ui.tool_spinner(f"正在执行 {action}"):
                res = git_ops.sync_remote(self.ctx, path=path, action=action)
            ok = bool(res.get("success", False))
            self.ui.print_tool_done(name, f"{action} {'完成' if ok else '未完成（分叉）'}", ok=ok)
            return res

        return {"error": f"未知 L2 工具：{name}"}
