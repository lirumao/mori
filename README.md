# mori

轻量级 Windows 终端 Git & Worktree 专职 AI Agent（仅对接 DeepSeek API）。

用自然语言管理分支、Worktree 沙盒、智能生成 `.gitignore`、规范写提交备注、安全合并与推送，所有写操作均有分级人工确认闸门，绝不碰你的业务源码。

---

## Windows 快速上手（3 步搞定）

### 前置条件
打开 **Windows Terminal**（或 PowerShell），确认电脑已安装：
1. **Python 3.11+**（安装时请勾选 `Add python.exe to PATH`）：`python --version`
2. **Git for Windows**：`git --version`

### 第 1 步：下载代码
在 PowerShell 里找一个固定目录（例如 `D:\Tools`）克隆本仓库：

```powershell
git clone https://github.com/lirumao/mori.git
cd mori
```

### 第 2 步：安装 `mori` 命令
在 `mori` 目录下执行：

```powershell
pip install -e .
```

安装完成后，你在电脑上的**任意项目目录**里都可以直接敲 `mori` 启动。

### 第 3 步：进入你的项目并启动
切换到你平时写代码的任意 Git 项目目录，输入 `mori` 回车：

```powershell
cd D:\Projects\my-app
mori
```

- **首次启动配置 Key**：终端会自动提示你输入 DeepSeek API Key，粘贴回车后会自动保存到 `C:\Users\<你的用户名>\.mori.env`，之后每次启动自动读取，无需重复配置。（也可以自行设置系统环境变量 `DEEPSEEK_API_KEY`，环境变量优先级更高。）
- **非 Git 目录启动**：如果当前文件夹还没初始化 Git，`mori` 会询问是否帮你执行 `git init`。

---

## 日常怎么用

启动后直接用中文提需求即可，例如：

- **初始化忽略规则**：「刚建的项目，帮我智能生成一下 `.gitignore`」
- **普通分支开发**：「从 main 新建一个 `feat/login` 分支」
- **多目录 Worktree 并行**：「帮我为 `feat/pay` 建个 worktree 沙盒」（自动在同级目录建 `../项目名-feat-pay`，并只拷贝 `.env` / `.env.local`）
- **规范提交**：「帮我看看改了啥，写个规范备注提交一下」（会先检查改动、提醒杂糅或调试垃圾，确认时支持按 `[e]` 修改备注）
- **合并与清理**：「把 `feat/login` 合并回 main，顺便清理源分支」（采用 Squash Merge，遇冲突自动 `git reset --merge` 恢复干净并给出给编程 AI 的修复提示词）
- **远程同步**：「推送到远程」 / 「拉取远程最新代码」（严禁 `--force`）

### `@` 临时只读引用
输入 `@` 会弹出项目文件/目录补全菜单：
- `@README.md`：临时只读该文件内容（上限 8000 字符）
- `@docs/`：仅读取目录树与 `.md`/`.txt` 文档（不打包源码）
- `.env*`、`*.key`、`*.pem`、`*secret*`、`*credential*` 永久黑名单拦截

### 常用斜杠命令
| 命令 | 作用 |
| --- | --- |
| `/status` | 本地快查当前分支、所有本地分支、Worktree 与工作区状态（零 API 消耗） |
| `/compact` | 本地折叠历史 diff 与 `@` 引用；若上下文仍超 40% 可选调用 API 摘要压缩 |
| `/clear` | 清空当前对话历史 |
| `/help` | 查看帮助 |
| `/exit` | 优雅退出（也可直接按 `Ctrl+D` 或 `Ctrl+C`） |

---

## Windows 常见问题

### 1. 敲 `mori` 提示「无法将 mori 识别为 cmdlet / 内部或外部命令」
这是因为 Python 的 `Scripts` 目录还没加进系统 `PATH`。有两个办法：
- **临时直接运行**：`python -m mori.main`
- **永久解决**：把 `C:\Users\<你的用户名>\AppData\Local\Programs\Python\Python312\Scripts`（按你实际 Python 版本调整）加入 Windows 环境变量 `PATH`，然后重开终端。

### 2. 如何更新到最新版？
因为是用 `pip install -e .` 安装的，以后只需要回到 `mori` 目录拉取最新代码即可立刻生效：

```powershell
cd D:\Tools\mori
git pull
```

### 3. 如何运行自动化测试或卸载？
```powershell
# 运行测试
pip install -e ".[dev]"
pytest -v

# 卸载
pip uninstall mori
```
