"""DeepSeek dual-loop AI Agent, System Prompt, and safe context compaction."""

from __future__ import annotations

import json
from typing import Any

from openai import OpenAI

from mori import git_ops
from mori.context_at import resolve_at_references
from mori.git_ops import RepoContext
from mori.tools import TOOL_SCHEMAS, ToolExecutor
from mori.ui import MoriUI

DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-chat"
MAX_TOOL_STEPS = 8
CONTEXT_WINDOW_CHARS = 64_000
COMPACT_LLM_THRESHOLD = 0.40  # 40% (~25.6K chars)

AT_MARKER_START = "\n\n<<<MORI_AT_CONTEXT>>>\n"
AT_MARKER_END = "\n<<<END_MORI_AT_CONTEXT>>>"

SYSTEM_PROMPT_TEMPLATE = """你是 mori，一款轻量级终端 Git & Worktree 专职 AI Agent。

## 沟通风格
- 克制、说人话、结论先行，普通回复控制在 3～6 行内。
- 不使用彩色 Emoji，仅使用简洁中文与必要的代码/路径反引号。
- 严禁代写、修改或删除任何业务源码；若用户要求写代码、修 Bug 或改业务文件，礼貌拒绝并引导其前往对应分支或 Worktree 目录交给编程 AI 处理。
- 项目初始化或需要忽略临时/构建产物时，可根据 `get_repo_status` 与 `get_project_tree` 智能判断技术栈，调用 `update_gitignore` 生成或追加 `.gitignore` 规则。

## Commit SOP（提交规范）
1. 提交前必须先调用 `get_repo_status` 与 `get_diff_summary` 了解改动。
2. 若发现多模块改动杂糅、疑似调试垃圾（如临时打印/测试文件）或在主分支上做较大改动，主动简短提醒用户。
3. 提交备注严格采用 `类型: 中文说明`（总长 ≤25 字，类型仅限 `feat`/`fix`/`style`/`refactor`/`docs`/`chore`）。
4. 发起 `commit_changes` 前，仅用 3 行概括：
   - 变动范围：...
   - 变动内容：...
   - 拟定备注：...
5. 提交成功后，仅用 1 行简洁回执收尾（包含短 hash、分支名与工作区是否干净）。

## 合并与冲突规范
- `merge_branch_to_main` 成功后，仅汇报合并结果，并主动询问用户是否顺便清理对应源分支或 Worktree（若用户同意，再调用对应 L2 清理工具）。
- 若合并发生冲突并已自动中止，清晰列出所有冲突文件名，并附带一段可直接复制给编程 AI 的修复提示词。

## 当前实时现场（静默探测）
- 主仓库根目录：{root_dir}
- 当前工作目录：{cwd}
- 主分支：{main_branch}
- 当前分支：{current_branch}
- Worktree 数量：{worktree_count}
- 工作区状态：{clean_status}
{extra_note}"""


def build_system_prompt(ctx: RepoContext) -> tuple[str, dict[str, Any]]:
    """Silently probe live repo state and build the system prompt."""
    try:
        status = git_ops.get_repo_status(ctx)
        wts = git_ops.list_worktrees(ctx)
        current_branch = status["branch"]
        wt_count = len(wts)
        clean_status = "干净" if status["is_clean"] else "有未提交改动"
        extra_note = (
            "- 注意：当前仓库尚未有任何初始提交（0 commits），部分历史/对比功能处于降级状态。"
            if not status["has_commits"]
            else ""
        )
    except Exception:
        current_branch = ctx.main_branch
        wt_count = 1
        clean_status = "未知"
        extra_note = ""

    prompt = SYSTEM_PROMPT_TEMPLATE.format(
        root_dir=ctx.root_dir,
        cwd=ctx.cwd,
        main_branch=ctx.main_branch,
        current_branch=current_branch,
        worktree_count=wt_count,
        clean_status=clean_status,
        extra_note=extra_note,
    ).strip()
    meta = {
        "branch": current_branch,
        "worktree_count": wt_count,
        "clean_status": clean_status,
    }
    return prompt, meta


def estimate_chars(messages: list[dict[str, Any]]) -> int:
    total = 0
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str):
            total += len(content)
        tool_calls = msg.get("tool_calls")
        if tool_calls:
            total += len(json.dumps(tool_calls, ensure_ascii=False))
    return total


def validate_message_pairing(messages: list[dict[str, Any]]) -> bool:
    """Verify every assistant tool_calls block is immediately followed by matching tool_call_ids."""
    i = 0
    while i < len(messages):
        msg = messages[i]
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            expected_ids = [tc["id"] for tc in msg["tool_calls"]]
            j = i + 1
            seen_ids: list[str] = []
            while j < len(messages) and messages[j].get("role") == "tool":
                seen_ids.append(messages[j].get("tool_call_id", ""))
                j += 1
            if seen_ids != expected_ids:
                return False
            i = j
        elif msg.get("role") == "tool":
            # Orphan tool message without preceding assistant tool_calls
            return False
        else:
            i += 1
    return True


def fold_old_context(messages: list[dict[str, Any]], keep_recent_user_turns: int = 2) -> int:
    """In-place fold get_diff_summary tool outputs and @ injected blocks older than N user turns.

    Strictly preserves message structure and tool_call_id pairing.
    Returns number of folded items.
    """
    user_indices = [idx for idx, m in enumerate(messages) if m.get("role") == "user"]
    if keep_recent_user_turns <= 0:
        cutoff_idx = len(messages)
    elif len(user_indices) <= keep_recent_user_turns:
        return 0
    else:
        cutoff_idx = user_indices[-keep_recent_user_turns]

    # Map tool_call_id -> tool name for messages before cutoff
    diff_tool_ids: set[str] = set()
    for idx in range(cutoff_idx):
        m = messages[idx]
        if m.get("role") == "assistant" and m.get("tool_calls"):
            for tc in m["tool_calls"]:
                fn = tc.get("function") or {}
                if fn.get("name") == "get_diff_summary":
                    diff_tool_ids.add(tc["id"])

    folded = 0
    for idx in range(cutoff_idx):
        m = messages[idx]
        role = m.get("role")
        content = m.get("content")
        if role == "tool" and m.get("tool_call_id") in diff_tool_ids:
            if isinstance(content, str) and not content.startswith("[已折叠: get_diff_summary"):
                m["content"] = "[已折叠: get_diff_summary 历史输出]"
                folded += 1
        elif role == "user" and isinstance(content, str) and AT_MARKER_START in content:
            start = content.index(AT_MARKER_START)
            end = content.find(AT_MARKER_END, start)
            if end != -1:
                new_content = (
                    content[:start]
                    + "\n[已折叠: 历史 @ 引用内容]"
                    + content[end + len(AT_MARKER_END) :]
                )
                m["content"] = new_content
                folded += 1
    return folded


class MoriAgent:
    """DeepSeek-powered dual-loop Git & Worktree Agent."""

    def __init__(
        self,
        ctx: RepoContext,
        ui: MoriUI,
        api_key: str | None = None,
        client: Any | None = None,
    ) -> None:
        self.ctx = ctx
        self.ui = ui
        self.executor = ToolExecutor(ctx, ui)
        self.client = client or OpenAI(api_key=api_key, base_url=DEEPSEEK_BASE_URL)
        self.messages: list[dict[str, Any]] = []
        self.last_meta: dict[str, Any] = {
            "branch": ctx.main_branch,
            "worktree_count": 1,
            "clean_status": "干净",
        }

    def clear_history(self) -> None:
        self.messages.clear()

    def estimate_context_ratio(self) -> float:
        return min(1.0, estimate_chars(self.messages) / CONTEXT_WINDOW_CHARS)

    def estimate_context_pct(self) -> int:
        return int(round(self.estimate_context_ratio() * 100))

    def compact(self) -> str:
        """Hybrid /compact: deterministic local fold first; optional LLM summary if still > 40%."""
        folded = fold_old_context(self.messages, keep_recent_user_turns=0)
        ratio = self.estimate_context_ratio()
        pct = int(round(ratio * 100))

        if ratio <= COMPACT_LLM_THRESHOLD:
            return f"已完成本地确定性折叠（共折叠 {folded} 处大文本，零 API 消耗），当前上下文估算约 {pct}%。"

        # Still > 40%: ask user whether to invoke DeepSeek API to summarize earlier turns
        choice = self.ui.confirm_block(
            level="L1",
            title="上下文仍超过 40%，是否调用 DeepSeek 生成摘要压缩？",
            details=[
                ("本地折叠", f"已折叠 {folded} 处大文本"),
                ("当前估算占比", f"{pct}%（约 {estimate_chars(self.messages)} 字符）"),
            ],
            prompt_hint="[y] 调用 API 压缩早期对话 / [n] 仅保留本地折叠结果",
        )
        if choice.lower() != "y":
            return f"已保留本地折叠结果（折叠 {folded} 处），当前上下文估算约 {pct}%。"

        return self._llm_summarize_older_turns()

    def _llm_summarize_older_turns(self) -> str:
        user_indices = [idx for idx, m in enumerate(self.messages) if m.get("role") == "user"]
        if len(user_indices) <= 2:
            return "当前对话轮次较少，无需进一步摘要压缩。"

        split_idx = user_indices[-2]
        older = self.messages[:split_idx]
        recent = self.messages[split_idx:]

        transcript_lines: list[str] = []
        for m in older:
            role = m.get("role", "")
            content = m.get("content") or ""
            if role in ("user", "assistant") and content:
                transcript_lines.append(f"{role}: {content[:600]}")

        summary_prompt = (
            "请将以下 mori 对话历史压缩为 3~5 条简明要点（保留关键分支名、Worktree 路径与已完成操作）：\n\n"
            + "\n".join(transcript_lines)
        )
        resp = self.client.chat.completions.create(
            model=DEEPSEEK_MODEL,
            messages=[
                {"role": "system", "content": "你是对话摘要助手，只输出精炼中文要点。"},
                {"role": "user", "content": summary_prompt},
            ],
            stream=False,
        )
        summary_text = (resp.choices[0].message.content or "").strip()
        self.messages = [
            {"role": "user", "content": f"[历史对话摘要]\n{summary_text}"},
            {"role": "assistant", "content": "已了解上述历史上下文，请继续。"},
            *recent,
        ]
        new_pct = self.estimate_context_pct()
        return f"已完成摘要压缩，当前上下文估算约 {new_pct}%。"

    def chat(self, user_input: str) -> str:
        """Run one user turn with `@` resolution, context slimming, and inner tool-calling loop."""
        at_block, warnings = resolve_at_references(user_input, self.ctx.cwd)
        for w in warnings:
            self.ui.print_warning(w)

        full_user_content = user_input
        if at_block:
            full_user_content = f"{user_input}{AT_MARKER_START}{at_block}{AT_MARKER_END}"

        self.messages.append({"role": "user", "content": full_user_content})
        fold_old_context(self.messages, keep_recent_user_turns=2)

        system_prompt, meta = build_system_prompt(self.ctx)
        self.last_meta = meta

        final_reply = ""
        for step in range(MAX_TOOL_STEPS):
            api_messages = [{"role": "system", "content": system_prompt}, *self.messages]
            content_text, tool_calls = self._stream_once(api_messages)

            if tool_calls:
                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": content_text or None,
                    "tool_calls": tool_calls,
                }
                self.messages.append(assistant_msg)

                for tc in tool_calls:
                    fn_name = tc["function"]["name"]
                    fn_args = tc["function"]["arguments"]
                    result = self.executor.execute(fn_name, fn_args)
                    self.messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(result, ensure_ascii=False),
                        }
                    )
                # Refresh live meta after tool execution
                _, self.last_meta = build_system_prompt(self.ctx)
                continue

            self.messages.append({"role": "assistant", "content": content_text})
            final_reply = content_text
            break
        else:
            limit_msg = f"已达到单轮最大工具调用步数上限（{MAX_TOOL_STEPS} 步），已自动停止。请确认当前状态后继续。"
            self.ui.print_warning(limit_msg)
            self.messages.append({"role": "assistant", "content": limit_msg})
            final_reply = limit_msg

        return final_reply

    def _stream_once(
        self, api_messages: list[dict[str, Any]]
    ) -> tuple[str, list[dict[str, Any]]]:
        """Stream one DeepSeek chat completion, rendering text and stitching tool_calls."""
        stream = self.client.chat.completions.create(
            model=DEEPSEEK_MODEL,
            messages=api_messages,
            tools=TOOL_SCHEMAS,
            stream=True,
        )

        content_chunks: list[str] = []
        tc_map: dict[int, dict[str, Any]] = {}
        printed_prefix = False

        for chunk in stream:
            if not getattr(chunk, "choices", None):
                continue
            delta = chunk.choices[0].delta
            if delta is None:
                continue

            delta_content = getattr(delta, "content", None)
            if delta_content:
                if not printed_prefix:
                    self.ui.print_assistant_prefix()
                    printed_prefix = True
                self.ui.stream_text(delta_content)
                content_chunks.append(delta_content)

            delta_tcs = getattr(delta, "tool_calls", None)
            if delta_tcs:
                for tc_delta in delta_tcs:
                    idx = getattr(tc_delta, "index", 0)
                    entry = tc_map.setdefault(
                        idx,
                        {
                            "id": "",
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        },
                    )
                    if getattr(tc_delta, "id", None):
                        entry["id"] = tc_delta.id
                    fn = getattr(tc_delta, "function", None)
                    if fn is not None:
                        if getattr(fn, "name", None):
                            entry["function"]["name"] += fn.name
                        if getattr(fn, "arguments", None):
                            entry["function"]["arguments"] += fn.arguments

        if printed_prefix:
            self.ui.end_stream()

        tool_calls = [tc_map[i] for i in sorted(tc_map.keys())]
        return "".join(content_chunks), tool_calls
