"""Warm stone dark terminal UI components for mori."""

from __future__ import annotations

import re
from contextlib import contextmanager
from typing import Callable, Iterator

from prompt_toolkit.formatted_text import HTML
from prompt_toolkit.styles import Style
from rich.console import Console
from rich.markup import escape
from rich.text import Text

# Warm Stone Dark 24-bit palette
COLOR_ACCENT = "#D97757"
COLOR_TEXT = "#DDDAD3"
COLOR_USER_TEXT = "#F4F2ED"
COLOR_USER_BG = "#252320"
COLOR_CODE = "#E5B59B"
COLOR_CODE_BG = "#272420"
COLOR_MUTED = "#6E6B64"
COLOR_SUBTLE = "#9B978E"
COLOR_SUCCESS = "#7FA68A"
COLOR_L1 = "#D4A359"
COLOR_L1_BAR = "#7A623B"
COLOR_L2 = "#C95D5B"
COLOR_L2_BAR = "#7D4342"

_KEY_RE = re.compile(r"(\[[a-zA-Z]\])")

PROMPT_STYLE = Style.from_dict(
    {
        "prompt": f"bold {COLOR_ACCENT}",
        "bottom-toolbar": f"bg:#1E1D1B {COLOR_MUTED}",
        "bottom-toolbar.text": f"{COLOR_MUTED}",
        "completion-menu.completion": f"bg:#262522 {COLOR_TEXT}",
        "completion-menu.completion.current": f"bg:{COLOR_ACCENT} #1A1917 bold",
        "completion-menu.meta.completion": f"bg:#262522 {COLOR_MUTED}",
        "completion-menu.meta.completion.current": "bg:#C26647 #1A1917",
    }
)


def _format_prompt_hint(hint: str) -> Text:
    """Highlight [y]/[e]/[n]/[s] shortcut keys inside confirmation hints using Rich Text."""
    out = Text()
    pos = 0
    for m in _KEY_RE.finditer(hint):
        if m.start() > pos:
            out.append(hint[pos : m.start()], style=COLOR_MUTED)
        out.append(m.group(1), style=f"bold {COLOR_USER_TEXT}")
        pos = m.end()
    if pos < len(hint):
        out.append(hint[pos:], style=COLOR_MUTED)
    return out


class MoriUI:
    """Minimalist, flicker-free terminal UI using Rich (no fullscreen TUI, no emoji)."""

    def __init__(
        self,
        console: Console | None = None,
        input_fn: Callable[[str], str] | None = None,
    ) -> None:
        self.console = console or Console(highlight=False)
        self._input_fn = input_fn or input
        self._in_code_span = False

    def print_banner(self, branch: str, root_dir: str, has_commits: bool = True) -> None:
        self.console.print()
        header = Text()
        header.append("mori", style=f"bold {COLOR_ACCENT}")
        header.append("  ·  Git & Worktree Agent", style=COLOR_MUTED)
        self.console.print(header)
        self.console.print(
            f"[{COLOR_MUTED}]仓库：{escape(root_dir)}  ·  分支：{escape(branch)}[/{COLOR_MUTED}]"
        )
        if not has_commits:
            self.console.print(
                f"[{COLOR_L1}]● 提示：当前仓库尚未有任何初始提交（0 commits），只读工具已优雅降级。[/{COLOR_L1}]"
            )
        self.print_divider()

    def print_divider(self) -> None:
        width = min(self.console.size.width or 72, 72)
        self.console.print(f"[{COLOR_MUTED}]{'─' * width}[/{COLOR_MUTED}]")

    def print_user_message(self, text: str) -> None:
        """Render a user turn with a subtle warm background strip to distinguish from AI replies."""
        self.console.print()
        self.console.print(
            f"[on {COLOR_USER_BG}] [bold {COLOR_ACCENT}]❯[/bold {COLOR_ACCENT}] "
            f"[{COLOR_USER_TEXT}]{escape(text)}[/{COLOR_USER_TEXT}] [/on {COLOR_USER_BG}]",
            highlight=False,
        )

    def print_info(self, message: str) -> None:
        self.console.print(f"[{COLOR_MUTED}]· {escape(message)}[/{COLOR_MUTED}]")

    def print_success(self, message: str) -> None:
        self.console.print(f"[{COLOR_SUCCESS}]● {escape(message)}[/{COLOR_SUCCESS}]")

    def print_warning(self, message: str) -> None:
        self.console.print(f"[{COLOR_L1}]● {escape(message)}[/{COLOR_L1}]")

    def print_error(self, message: str) -> None:
        self.console.print(f"[{COLOR_L2}]✕ {escape(message)}[/{COLOR_L2}]")

    def print_assistant_prefix(self) -> None:
        self._in_code_span = False
        self.console.print()
        self.console.print(f"[bold {COLOR_ACCENT}]mori[/bold {COLOR_ACCENT}]")

    def stream_text(self, chunk: str) -> None:
        """Stream text with lightweight inline `code` highlighting and zero flicker."""
        if "`" not in chunk:
            style = f"{COLOR_CODE} on {COLOR_CODE_BG}" if self._in_code_span else COLOR_TEXT
            self.console.print(chunk, style=style, end="", markup=False, highlight=False)
            return

        parts = chunk.split("`")
        for idx, part in enumerate(parts):
            if part:
                style = f"{COLOR_CODE} on {COLOR_CODE_BG}" if self._in_code_span else COLOR_TEXT
                self.console.print(part, style=style, end="", markup=False, highlight=False)
            if idx < len(parts) - 1:
                self._in_code_span = not self._in_code_span

    def end_stream(self) -> None:
        self._in_code_span = False
        self.console.print()

    @contextmanager
    def tool_spinner(self, label: str) -> Iterator[None]:
        if not self.console.is_terminal:
            yield
            return
        with self.console.status(
            f"[{COLOR_MUTED}]· {escape(label)}...[/{COLOR_MUTED}]",
            spinner="dots",
            spinner_style=COLOR_ACCENT,
        ):
            yield

    def print_tool_done(self, tool_name: str, summary: str, ok: bool = True) -> None:
        dot = f"[{COLOR_SUCCESS}]●[/{COLOR_SUCCESS}]" if ok else f"[{COLOR_L2}]✕[/{COLOR_L2}]"
        sum_color = COLOR_SUBTLE if ok else COLOR_L2
        self.console.print(
            f"  {dot} [{COLOR_MUTED}]{escape(tool_name)}[/{COLOR_MUTED}] "
            f"[{COLOR_MUTED}]·[/{COLOR_MUTED}] [{sum_color}]{escape(summary)}[/{sum_color}]",
            highlight=False,
        )

    def confirm_block(
        self,
        level: str,
        title: str,
        details: list[tuple[str, str]],
        prompt_hint: str,
        warning: str | None = None,
    ) -> str:
        """Render a borderless left-bar confirmation block and return raw user choice."""
        badge_color = COLOR_L1 if level == "L1" else COLOR_L2
        bar_color = COLOR_L1_BAR if level == "L1" else COLOR_L2_BAR
        self.console.print()
        self.console.print(
            f"[{bar_color}]│[/{bar_color}] [bold {badge_color}]{escape(level)}[/bold {badge_color}] "
            f"[{COLOR_USER_TEXT}]{escape(title)}[/{COLOR_USER_TEXT}]",
            highlight=False,
        )
        if warning:
            self.console.print(
                f"[{bar_color}]│[/{bar_color}] [{COLOR_L2}]● {escape(warning)}[/{COLOR_L2}]",
                highlight=False,
            )
        for key, val in details:
            self.console.print(
                f"[{bar_color}]│[/{bar_color}] [{COLOR_MUTED}]{escape(key)}：[/{COLOR_MUTED}][{COLOR_TEXT}]{escape(val)}[/{COLOR_TEXT}]",
                highlight=False,
            )
        hint_line = Text("│ ", style=bar_color)
        hint_line.append_text(_format_prompt_hint(prompt_hint))
        self.console.print(hint_line)
        try:
            answer = self._input_fn("  ❯ ")
        except (EOFError, KeyboardInterrupt):
            return "n"
        return answer.strip()

    def ask_edit_value(self, label: str, current_value: str) -> str:
        """Prompt user for an edited value; empty input keeps current_value."""
        self.console.print(
            f"  [{COLOR_MUTED}]当前{escape(label)}：{escape(current_value)}[/{COLOR_MUTED}]",
            highlight=False,
        )
        try:
            new_val = self._input_fn(f"  新{label}（回车保持不变）❯ ")
        except (EOFError, KeyboardInterrupt):
            return current_value
        new_val = new_val.strip()
        return new_val if new_val else current_value

    def make_bottom_toolbar(
        self,
        branch: str,
        worktree_count: int,
        ctx_pct: int,
    ) -> HTML:
        return HTML(
            f" <b>{branch}</b> │ wt:{worktree_count} │ deepseek-chat │ "
            f"ctx {ctx_pct}% │ @ 引用  /clear  /compact "
        )
