# mori

轻量级 Windows 终端 Git & Worktree 专职 AI Agent（仅对接 DeepSeek API）。

## 特性
- **双工作流支持**：同时支持当前目录普通分支与多目录 Worktree 沙盒并行开发。
- **物理防呆安全**：13 个严格白名单工具 + L0/L1/L2 分级审批闸门；无万能 shell，无业务源码写工具。
- **极简低依赖**：仅依赖 `openai`、`rich`、`prompt_toolkit`、`python-dotenv`，底层全量使用系统 `git`（强制 UTF-8 与 `core.quotepath=false`）。
- **克制美学**：暖石暗色终端流式输出，支持 `@` 模糊只读引用（自动屏蔽 `.env*`/`*.key`/`*.pem`/`*secret*`/`*credential*`）。

## 安装

需要 Python 3.11+ 与系统 `git`：

```bash
pip install -e .
```

如需运行自动化测试：

```bash
pip install -e ".[dev]"
pytest -v
```

## 配置与启动

优先读取环境变量 `DEEPSEEK_API_KEY`，其次读取 `~/.mori.env`。首次启动若未配置，终端会引导输入并自动保存至 `~/.mori.env`。

在任意 Git 仓库（或 Worktree 子目录）中运行：

```bash
mori
```

## 常用斜杠命令
- `/status`：本地快查分支、Worktree 与工作区状态（不消耗 API）
- `/compact`：本地折叠历史 diff 与 `@` 引用；超 40% 时可选调用 API 摘要压缩
- `/clear`：清空对话历史
- `/help`：查看帮助
- `/exit`：退出（或按 `Ctrl+D` / `Ctrl+C`）
