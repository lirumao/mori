"""@ on-demand read-only context injection and sensitive file blacklist."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Iterable

from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.document import Document

from mori.git_ops import run_git

MAX_AT_CHARS = 8000
DOC_EXTENSIONS: frozenset[str] = frozenset({".md", ".txt"})

# Hardcoded permanent blacklist patterns (case-insensitive)
BLACKLIST_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.env",
    "*.key",
    "*.pem",
    "*secret*",
    "*credential*",
)

AT_TOKEN_RE = re.compile(r"(?:^|\s)@([^\s@]+)")


def is_blacklisted(rel_path: str) -> bool:
    """Return True if any path segment or the filename matches the sensitive blacklist."""
    norm = rel_path.replace("\\", "/").strip("/")
    if not norm:
        return False
    parts = norm.split("/")
    for part in parts:
        low = part.lower()
        for pat in BLACKLIST_PATTERNS:
            if fnmatch.fnmatch(low, pat):
                return True
    low_full = norm.lower()
    for pat in BLACKLIST_PATTERNS:
        if fnmatch.fnmatch(low_full, pat):
            return True
    return False


def list_completable_targets(cwd: Path) -> list[tuple[str, bool]]:
    """Return sorted list of (rel_path, is_dir) from `git ls-files`, excluding blacklisted paths."""
    proc = run_git(["ls-files"], cwd=cwd, check=False)
    files: list[str] = []
    dirs: set[str] = set()

    for line in proc.stdout.splitlines():
        rel = line.strip().replace("\\", "/")
        if not rel or is_blacklisted(rel):
            continue
        files.append(rel)
        parts = rel.split("/")
        for i in range(1, len(parts)):
            d = "/".join(parts[:i])
            if not is_blacklisted(d):
                dirs.add(d)

    # Also include top-level non-blacklisted directories if repo has 0 tracked files
    if not files and cwd.is_dir():
        for entry in sorted(cwd.iterdir()):
            if entry.name == ".git" or is_blacklisted(entry.name):
                continue
            if entry.is_dir():
                dirs.add(entry.name)
            elif entry.is_file():
                files.append(entry.name)

    targets: list[tuple[str, bool]] = [(d + "/", True) for d in sorted(dirs)]
    targets.extend((f, False) for f in sorted(files))
    return targets


class AtPathCompleter(Completer):
    """prompt_toolkit Completer for `@` file and directory fuzzy completion."""

    def __init__(self, cwd: Path) -> None:
        self.cwd = cwd

    def get_completions(
        self, document: Document, complete_event: object
    ) -> Iterable[Completion]:
        text_before = document.text_before_cursor
        match = re.search(r"(?:^|\s)@([^\s@]*)$", text_before)
        if not match:
            return
        query = match.group(1).lower()
        targets = list_completable_targets(self.cwd)
        for rel, is_dir in targets:
            if not query or query in rel.lower():
                meta = "dir" if is_dir else "file"
                yield Completion(
                    rel,
                    start_position=-len(match.group(1)),
                    display=rel,
                    display_meta=meta,
                )


def _read_text_truncated(path: Path, max_chars: int) -> tuple[str, bool]:
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"[读取失败：{exc}]", False
    if len(content) > max_chars:
        suffix = f"\n... [已截断，原始长度 {len(content)} 字符，上限 {max_chars} 字符]"
        cut = max(0, max_chars - len(suffix))
        return content[:cut] + suffix, True
    return content, False


def _read_folder_context(cwd: Path, folder: Path, max_chars: int = MAX_AT_CHARS) -> str:
    """Read a folder's file tree + .md/.txt docs only (strictly no source code), capped at max_chars."""
    rel_folder = folder.relative_to(cwd).as_posix()
    tree_lines: list[str] = [f"[目录结构：{rel_folder}/]"]
    doc_files: list[Path] = []

    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(cwd).as_posix()
        if ".git" in p.parts or is_blacklisted(rel):
            continue
        sub_rel = p.relative_to(folder).as_posix()
        if p.is_dir():
            tree_lines.append(f"  {sub_rel}/")
        else:
            tree_lines.append(f"  {sub_rel}")
            if p.suffix.lower() in DOC_EXTENSIONS:
                doc_files.append(p)

    parts: list[str] = ["\n".join(tree_lines)]
    used = len(parts[0])

    for doc in doc_files:
        if used >= max_chars:
            parts.append(f"\n... [目录文档已达 {max_chars} 字符上限，其余省略]")
            break
        rel_doc = doc.relative_to(cwd).as_posix()
        header = f"\n--- 文档：{rel_doc} ---\n"
        remaining = max_chars - used - len(header)
        if remaining <= 0:
            break
        body, _ = _read_text_truncated(doc, remaining)
        chunk = header + body
        parts.append(chunk)
        used += len(chunk)

    result = "".join(parts)
    if len(result) > max_chars:
        suffix = f"\n... [已截断至 {max_chars} 字符]"
        result = result[: max(0, max_chars - len(suffix))] + suffix
    return result


def resolve_at_references(
    user_text: str,
    cwd: Path,
    max_chars: int = MAX_AT_CHARS,
) -> tuple[str, list[str]]:
    """Parse `@path` tokens in user_text, returning (injected_block, warnings)."""
    cwd_resolved = cwd.resolve()
    tokens = AT_TOKEN_RE.findall(user_text)
    if not tokens:
        return "", []

    seen: set[str] = set()
    blocks: list[str] = []
    warnings: list[str] = []

    for raw_token in tokens:
        token = raw_token.rstrip("/\\")
        if not token or token in seen:
            continue
        seen.add(token)

        if is_blacklisted(token):
            warnings.append(f"安全拦截：敏感路径 `@{raw_token}` 已被黑名单永久屏蔽。")
            continue

        target = (cwd_resolved / token).resolve()
        try:
            target.relative_to(cwd_resolved)
        except ValueError:
            warnings.append(f"安全拦截：`@{raw_token}` 超出当前仓库目录范围。")
            continue

        if not target.exists():
            warnings.append(f"未找到引用路径：`@{raw_token}`")
            continue

        if target.is_file():
            content, _ = _read_text_truncated(target, max_chars)
            blocks.append(f"[@文件引用: {token}]\n{content}")
        elif target.is_dir():
            content = _read_folder_context(cwd_resolved, target, max_chars)
            blocks.append(f"[@目录引用: {token}/]\n{content}")

    return "\n\n".join(blocks), warnings
