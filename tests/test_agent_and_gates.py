"""Tests for DeepSeek dual-loop streaming, approval gates (n/e), and context compaction."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

from mori import git_ops
from mori.agent import (
    AT_MARKER_END,
    AT_MARKER_START,
    MAX_TOOL_STEPS,
    MoriAgent,
    fold_old_context,
    validate_message_pairing,
)
from mori.git_ops import RepoContext
from mori.tools import ToolExecutor
from tests.conftest import make_ui


def _make_text_stream(text: str) -> list[Any]:
    return [
        SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content=ch, tool_calls=None))]
        )
        for ch in [text[: len(text) // 2], text[len(text) // 2 :]]
    ]


def _make_tool_call_stream(call_id: str, name: str, args_dict: dict[str, Any]) -> list[Any]:
    args_str = json.dumps(args_dict, ensure_ascii=False)
    mid = max(1, len(args_str) // 2)
    return [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id=call_id,
                                function=SimpleNamespace(name=name, arguments=args_str[:mid]),
                            )
                        ],
                    )
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id=None,
                                function=SimpleNamespace(name="", arguments=args_str[mid:]),
                            )
                        ],
                    )
                )
            ]
        ),
    ]


class FakeDeepSeekClient:
    """Scripted mock of OpenAI client for DeepSeek streaming & non-streaming calls."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self._responses.pop(0)


def test_dual_loop_multi_step_tool_convergence(git_repo: RepoContext) -> None:
    ui, _ = make_ui()
    client = FakeDeepSeekClient(
        [
            _make_tool_call_stream("call_1", "get_repo_status", {}),
            _make_tool_call_stream("call_2", "get_diff_summary", {}),
            _make_text_stream("当前在 main 分支，工作区干净。"),
        ]
    )
    agent = MoriAgent(ctx=git_repo, ui=ui, client=client)
    reply = agent.chat("帮我看看仓库状态")

    assert "main" in reply
    assert len(client.calls) == 3
    assert validate_message_pairing(agent.messages) is True


def test_max_tool_steps_protection(git_repo: RepoContext) -> None:
    ui, _ = make_ui()
    infinite_calls = [
        _make_tool_call_stream(f"call_{i}", "get_repo_status", {})
        for i in range(MAX_TOOL_STEPS + 2)
    ]
    client = FakeDeepSeekClient(infinite_calls)
    agent = MoriAgent(ctx=git_repo, ui=ui, client=client)
    reply = agent.chat("一直查状态")

    assert str(MAX_TOOL_STEPS) in reply
    assert len(client.calls) == MAX_TOOL_STEPS
    assert validate_message_pairing(agent.messages) is True


def test_gate_cancel_and_edit_flows(git_repo: RepoContext) -> None:
    # 1. User selects 'n' to cancel create_branch
    ui_cancel, _ = make_ui(["n"])
    exec_cancel = ToolExecutor(git_repo, ui_cancel)
    res_cancel = exec_cancel.execute("create_branch", {"branch_name": "feat/nope"})
    assert res_cancel.get("cancelled") is True
    assert git_ops.get_repo_status(git_repo)["branch"] == "main"

    # 2. User selects 'e' to edit branch name on create_branch -> executes immediately with new name
    ui_edit_br, _ = make_ui(["e", "feat/edited-branch"])
    exec_edit_br = ToolExecutor(git_repo, ui_edit_br)
    res_br = exec_edit_br.execute("create_branch", {"branch_name": "feat/old-name"})
    assert res_br["branch"] == "feat/edited-branch"

    # 3. User selects 'e' to edit commit message on commit_changes -> executes immediately
    (git_repo.root_dir / "note.txt").write_text("hello\n", encoding="utf-8")
    ui_edit_cm, _ = make_ui(["e", "docs: 修改后的提交备注"])
    exec_edit_cm = ToolExecutor(git_repo, ui_edit_cm)
    res_cm = exec_edit_cm.execute("commit_changes", {"message": "docs: 原始备注"})
    assert res_cm["message"] == "docs: 修改后的提交备注"
    assert res_cm["is_clean"] is True

    # 4. User selects 'e' to edit branch name on create_worktree -> executes immediately
    ui_edit_wt, _ = make_ui(["e", "feat/wt-edited"])
    exec_edit_wt = ToolExecutor(git_repo, ui_edit_wt)
    res_wt = exec_edit_wt.execute("create_worktree", {"branch_name": "feat/wt-orig"})
    assert res_wt["branch"] == "feat/wt-edited"
    assert "feat-wt-edited" in res_wt["path"]


def test_context_folding_and_hybrid_compact_preserves_tool_pairing(git_repo: RepoContext) -> None:
    ui, _ = make_ui(["y"])  # Confirm LLM summary when > 40%
    summary_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="- 已完成早期测试操作"))]
    )
    client = FakeDeepSeekClient([summary_resp])
    agent = MoriAgent(ctx=git_repo, ui=ui, client=client)

    # Build 4 turns with large diff output and @ context in turn 1
    agent.messages = [
        {"role": "user", "content": f"第一轮{AT_MARKER_START}{'X' * 5000}{AT_MARKER_END}"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_diff_1",
                    "type": "function",
                    "function": {"name": "get_diff_summary", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_diff_1", "content": "D" * 4000},
        {"role": "assistant", "content": "第一轮回复" + "R" * 15000},
        {"role": "user", "content": "第二轮" + "U" * 15000},
        {"role": "assistant", "content": "第二轮回复"},
        {"role": "user", "content": "第三轮"},
        {"role": "assistant", "content": "第三轮回复"},
        {"role": "user", "content": "第四轮"},
        {"role": "assistant", "content": "第四轮回复"},
    ]

    # Automatic fold keeps recent 2 user turns, folds turn 1's diff and @ block
    folded = fold_old_context(agent.messages, keep_recent_user_turns=2)
    assert folded == 2
    assert "[已折叠: get_diff_summary" in agent.messages[2]["content"]
    assert "[已折叠: 历史 @ 引用内容]" in agent.messages[0]["content"]
    assert validate_message_pairing(agent.messages) is True

    # Still > 40% (~30K / 64K) -> hybrid /compact triggers LLM summary after user confirms 'y'
    compact_msg = agent.compact()
    assert "摘要压缩" in compact_msg
    assert len(client.calls) == 1
    assert validate_message_pairing(agent.messages) is True
