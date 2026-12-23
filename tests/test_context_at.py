"""Tests for @ on-demand read-only context injection and sensitive blacklist."""

from __future__ import annotations

from prompt_toolkit.document import Document

from mori import git_ops
from mori.context_at import (
    MAX_AT_CHARS,
    AtPathCompleter,
    is_blacklisted,
    resolve_at_references,
)
from mori.git_ops import RepoContext


def test_at_single_file_truncation_8000_chars(git_repo: RepoContext) -> None:
    big_file = git_repo.root_dir / "big.txt"
    big_file.write_text("A" * 12000, encoding="utf-8")

    block, warnings = resolve_at_references("请看 @big.txt", git_repo.root_dir)
    assert not warnings
    assert "[@文件引用: big.txt]" in block
    assert "已截断" in block
    # Content part after header must be <= MAX_AT_CHARS
    body = block.split("\n", 1)[1]
    assert len(body) <= MAX_AT_CHARS


def test_at_folder_only_tree_and_md_txt_no_source_code(git_repo: RepoContext) -> None:
    docs_dir = git_repo.root_dir / "module"
    docs_dir.mkdir()
    (docs_dir / "guide.md").write_text("# 模块说明\n这是文档内容\n", encoding="utf-8")
    (docs_dir / "notes.txt").write_text("纯文本备注\n", encoding="utf-8")
    (docs_dir / "core_logic.py").write_text("PRIVATE_CODE_SHOULD_NOT_APPEAR = 42\n", encoding="utf-8")

    block, warnings = resolve_at_references("看看 @module/", git_repo.root_dir)
    assert not warnings
    assert "guide.md" in block
    assert "这是文档内容" in block
    assert "纯文本备注" in block
    # Filename appears in tree, but source code body MUST NOT appear
    assert "core_logic.py" in block
    assert "PRIVATE_CODE_SHOULD_NOT_APPEAR" not in block


def test_blacklist_blocks_completion_and_direct_input(git_repo: RepoContext) -> None:
    sensitive_files = [
        ".env",
        ".env.local",
        "server.key",
        "cert.pem",
        "my_secret_config.json",
        "aws_credentials.txt",
    ]
    for name in sensitive_files:
        (git_repo.root_dir / name).write_text("TOP_SECRET_VALUE\n", encoding="utf-8")
        assert is_blacklisted(name) is True

    # Track them to ensure even tracked sensitive files are never completed
    git_ops.run_git(["add", "-f", *sensitive_files], cwd=git_repo.root_dir, check=True)
    git_ops.commit_changes(git_repo, message="chore: 测试敏感文件拦截")

    # 1. Completion must exclude all blacklisted files
    completer = AtPathCompleter(git_repo.root_dir)
    doc = Document("@", cursor_position=1)
    completions = [c.text for c in completer.get_completions(doc, None)]
    for name in sensitive_files:
        assert name not in completions

    # 2. Direct manual @input must be 100% blocked
    prompt = " ".join(f"@{name}" for name in sensitive_files)
    block, warnings = resolve_at_references(prompt, git_repo.root_dir)
    assert block == ""
    assert "TOP_SECRET_VALUE" not in block
    assert len(warnings) == len(sensitive_files)
    assert all("黑名单" in w for w in warnings)
