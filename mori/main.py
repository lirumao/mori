"""CLI entry point, startup checks, slash commands, and outer dialogue loop for mori."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from dotenv import dotenv_values
from prompt_toolkit import PromptSession

from mori import git_ops
from mori.agent import MoriAgent
from mori.context_at import AtPathCompleter
from mori.git_ops import GitError, RepoContext
from mori.ui import PROMPT_STYLE, MoriUI

MORI_ENV_PATH = Path.home() / ".mori.env"


def load_or_prompt_api_key(
    ui: MoriUI,
    env_path: Path = MORI_ENV_PATH,
    input_fn: Callable[[str], str] | None = None,
) -> str | None:
    """Resolve DEEPSEEK_API_KEY from environment, ~/.mori.env, or interactive prompt."""
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key

    if env_path.is_file():
        values = dotenv_values(env_path)
        file_key = (values.get("DEEPSEEK_API_KEY") or "").strip()
        if file_key:
            os.environ["DEEPSEEK_API_KEY"] = file_key
            return file_key

    ui.print_warning("未检测到 DEEPSEEK_API_KEY 环境变量或 ~/.mori.env 配置。")
    ask = input_fn or input
    try:
        entered = ask("  请输入 DeepSeek API Key（留空取消）❯ ").strip()
    except (EOFError, KeyboardInterrupt):
        return None
    if not entered:
        return None

    env_path.parent.mkdir(parents=True, exist_ok=True)
    existing_lines: list[str] = []
    if env_path.is_file():
        existing_lines = [
            line
            for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if not line.strip().startswith("DEEPSEEK_API_KEY=")
        ]
    existing_lines.append(f"DEEPSEEK_API_KEY={entered}")
    env_path.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")
    os.environ["DEEPSEEK_API_KEY"] = entered
    ui.print_success(f"已保存 DeepSeek API Key 至 {env_path}")
    return entered


def ensure_git_context(
    cwd: Path,
    ui: MoriUI,
    input_fn: Callable[[str], str] | None = None,
) -> RepoContext | None:
    """Ensure cwd is a Git repo (offering `git init` if not) and return RepoContext."""
    if not git_ops.is_git_repo(cwd):
        ui.print_warning(f"当前目录不是 Git 仓库：{cwd}")
        ask = input_fn or input
        try:
            ans = ask("  是否在此目录执行 `git init`？[y/N] ❯ ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return None
        if ans != "y":
            ui.print_info("已取消初始化，退出 mori。")
            return None
        git_ops.init_git_repo(cwd)
        ui.print_success("已初始化空 Git 仓库。")

    return git_ops.detect_repo_context(cwd)


def print_local_status(ctx: RepoContext, ui: MoriUI) -> None:
    """Handle `/status` locally without consuming DeepSeek API."""
    status = git_ops.get_repo_status(ctx)
    wts = git_ops.list_worktrees(ctx)
    hist = git_ops.get_recent_history(ctx, limit=0)
    local_branches = hist["local_branches"]
    current = status["branch"]

    ui.print_info(f"当前目录：{status['path']}")
    ui.print_info(
        f"当前分支：{current}  ·  状态：{'干净' if status['is_clean'] else '有未提交改动'}"
    )
    if not status["has_commits"]:
        ui.print_warning("当前仓库尚未有任何初始提交（0 commits）。")
    if status["has_upstream"]:
        ui.print_info(f"远程同步：领先 {status['ahead']} / 落后 {status['behind']}")
    if status["staged"] or status["unstaged"] or status["untracked"]:
        ui.print_info(
            f"变动统计：已暂存 {len(status['staged'])} · 未暂存 {len(status['unstaged'])} · 未追踪 {len(status['untracked'])}"
        )

    if local_branches:
        wt_branches = {wt["branch"] for wt in wts if not wt["is_main"]}
        formatted_branches: list[str] = []
        for b in local_branches:
            if b == current:
                formatted_branches.append(f"*{b}")
            elif b in wt_branches:
                formatted_branches.append(f"{b} (wt)")
            else:
                formatted_branches.append(b)
        ui.print_info(f"本地分支（共 {len(local_branches)} 个）：{'  ·  '.join(formatted_branches)}")

    ui.print_info(f"Worktree 列表（共 {len(wts)} 个）：")
    for wt in wts:
        tag = "主仓库" if wt["is_main"] else "沙盒"
        clean = "干净" if wt["is_clean"] else "有改动"
        ui.print_info(f"  [{tag}] {wt['branch']} · {clean} · {wt['path']}")


def print_help(ui: MoriUI) -> None:
    """Handle `/help`."""
    ui.print_info("可用斜杠命令：")
    ui.print_info("  /status   本地快查当前分支、Worktree 与工作区状态（零 API 消耗）")
    ui.print_info("  /compact  折叠历史 diff 与 @ 引用；若仍超 40% 可选调用 API 摘要压缩")
    ui.print_info("  /clear    清空当前对话历史")
    ui.print_info("  /help     显示此帮助信息")
    ui.print_info("  /exit     优雅退出（也支持 Ctrl+D / Ctrl+C）")
    ui.print_info("提示：输入 `@` 可模糊补全并临时只读引用项目文件或目录文档（敏感文件已永久屏蔽）。")


def handle_slash_command(cmd: str, agent: MoriAgent, ui: MoriUI) -> bool:
    """Execute a slash command. Returns True if the session should exit."""
    low = cmd.strip().lower()
    if low in ("/exit", "/quit"):
        ui.print_info("再见。")
        return True
    if low == "/clear":
        agent.clear_history()
        ui.print_success("已清空对话历史。")
        return False
    if low == "/compact":
        msg = agent.compact()
        ui.print_success(msg)
        return False
    if low == "/status":
        print_local_status(agent.ctx, ui)
        return False
    if low == "/help":
        print_help(ui)
        return False
    ui.print_warning(f"未知命令：{cmd}。输入 /help 查看可用命令。")
    return False


def run() -> None:
    """Main entry point for the `mori` CLI."""
    ui = MoriUI()
    cwd = Path.cwd().resolve()

    try:
        ctx = ensure_git_context(cwd, ui)
    except GitError as exc:
        ui.print_error(str(exc))
        return
    if ctx is None:
        return

    api_key = load_or_prompt_api_key(ui)
    if not api_key:
        ui.print_info("未配置 DeepSeek API Key，退出 mori。")
        return

    agent = MoriAgent(ctx=ctx, ui=ui, api_key=api_key)
    status = git_ops.get_repo_status(ctx)
    wts = git_ops.list_worktrees(ctx)
    agent.last_meta = {
        "branch": status["branch"],
        "worktree_count": len(wts),
        "clean_status": "干净" if status["is_clean"] else "有未提交改动",
    }

    ui.print_banner(
        branch=status["branch"],
        root_dir=str(ctx.root_dir),
        has_commits=status["has_commits"],
    )

    session: PromptSession[str] = PromptSession(
        completer=AtPathCompleter(ctx.cwd),
        complete_while_typing=True,
        style=PROMPT_STYLE,
    )

    while True:
        try:
            user_input = session.prompt(
                [("class:prompt", "\n❯ ")],
                bottom_toolbar=lambda: ui.make_bottom_toolbar(
                    branch=str(agent.last_meta.get("branch", ctx.main_branch)),
                    worktree_count=int(agent.last_meta.get("worktree_count", 1)),
                    ctx_pct=agent.estimate_context_pct(),
                ),
            ).strip()
        except (EOFError, KeyboardInterrupt):
            ui.console.print()
            ui.print_info("再见。")
            break

        if not user_input:
            continue

        if user_input.startswith("/"):
            should_exit = handle_slash_command(user_input, agent, ui)
            if should_exit:
                break
            continue

        try:
            agent.chat(user_input)
        except KeyboardInterrupt:
            ui.console.print()
            ui.print_warning("已中断当前生成。")
        except Exception as exc:
            ui.print_error(f"请求失败：{exc}")


if __name__ == "__main__":
    run()
