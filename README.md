# mori

轻量级 Windows 终端 **Git & Worktree 专职 AI Agent**（仅对接 DeepSeek API）。

> **一句话定位**：编程 AI 负责写代码，`mori` 负责管 Git——用中文聊天就能完成建分支、开 Worktree 沙盒、写 `.gitignore`、写规范提交备注、安全合并与推送，不用背 Git 命令，也不会碰你的业务源码。

---

## Windows 安装（3 步搞定）

### 前置条件
打开 **Windows Terminal**（或 PowerShell），确保已安装：
- **Git for Windows**（`git --version` 可用）
- **Python 3.11+**（推荐使用 `uv`，或标准 `pip`）

### 第 1 步：下载代码
找一个固定目录（比如 `D:\Tools`）克隆仓库：

```powershell
git clone https://github.com/lirumao/mori.git
cd mori
```

### 第 2 步：安装全局 `mori` 命令
- **如果你用 `uv`（推荐，自动隔离环境）**：
  ```powershell
  uv tool install -e .
  ```
- **如果你用普通 `pip`**：
  ```powershell
  pip install -e .
  ```

### 第 3 步：在任意项目里启动
切到你要管理的任意项目文件夹（**哪怕是刚新建的空文件夹**），输入 `mori` 回车：

```powershell
cd D:\Projects\my-app
mori
```

- **首次启动配置 Key**：终端会提示输入 DeepSeek API Key，粘贴回车后自动保存到 `C:\Users\<你的用户名>\.mori.env`，以后每次启动自动读取。（也支持环境变量 `DEEPSEEK_API_KEY`，优先级更高。）
- **空文件夹自动建 Git**：如果当前目录还不是 Git 仓库，`mori` 会问你 `是否在此目录执行 git init？[y/N]`，输入 `y` 自动建好 `.git` 并进入。

---

## 怎么用？3 个最常用的实战场景

启动 `mori` 后，直接用自然语言跟它对话即可：

### 场景 1：新项目初始化（从空文件夹起步）
1. 在空文件夹里运行 `mori`，提示初始化 Git 时输入 `y`。
2. 放好你的项目文件后，直接说：
   - **「帮我智能生成一下 `.gitignore`」** → `mori` 会根据项目里的文件自动判断技术栈（Python/Node 等），列出规则等你按 `y` 写入。
   - **「帮我做第一次提交」** → 自动检查文件、生成规范备注，按 `y` 完成首个提交。

### 场景 2：日常普通分支开发（最轻量）
1. **开新分支**：说 **「新建一个 `feat/login` 分支」** → 自动创建并切过去。
2. **写代码**：照常在编辑器里用编程 AI 写代码。
3. **规范提交**：回来跟 `mori` 说 **「帮我看看改了啥，提交一下」** → 它会先读 diff，提醒你有没有夹杂调试代码，用 3 行概括改动并拟好 `类型: 中文说明` 备注；确认时按 `y` 提交，想改备注就按 `e`。
4. **切回主分支 / 合并**：
   - 只想先切回去：说 **「切回 main」**。
   - 写完要合并：说 **「把 `feat/login` 合并回 main，顺便把源分支删掉」** → 自动切回 `main` 做 Squash 合并，合并完再走二次确认安全清理分支。

### 场景 3：多任务并行开发（Worktree 沙盒）
想同时做两个互不干扰的功能，又不想来回切分支：
1. 说 **「帮我为 `feat/pay` 建个 worktree 沙盒」** → `mori` 会在同级目录建 `../项目名-feat-pay`，并自动把主目录的 `.env` / `.env.local` 拷过去。
2. 用编辑器打开那个新目录交给编程 AI 写代码（主目录完全不受影响）。
3. 写完后跟 `mori` 说 **「把 `feat/pay` 提交并合并回 main，顺便清理 worktree」** → 一条龙搞定。

---

## 安全确认机制（L0 / L1 / L2）

`mori` 采用程序级白名单，所有写操作在确认前绝不执行：

| 级别 | 包含操作 | 交互方式 |
| --- | --- | --- |
| **L0 只读** | 查状态、看 diff、看分支/Worktree/历史 | 自动执行，无需确认 |
| **L1 轻写** | 建分支、切分支、建 Worktree、提交、更新 `.gitignore` | 淡琥珀色细线确认块：`[y]` 确认 / `[e]` 修改参数 / `[n]` 取消 |
| **L2 高危** | 删分支、删 Worktree、合并到主分支、推拉远程 | 淡砖红色细线确认块；严禁删主分支、严禁 `--force`；合并冲突自动 `git reset --merge` 恢复干净现场 |

---

## `@` 引用与常用斜杠命令

### `@` 临时只读引用
输入框里敲 `@` 会弹出文件/目录补全菜单：
- `@README.md`：临时只读该文件内容（上限 8000 字符）
- `@docs/`：仅读取目录树与 `.md`/`.txt` 文档（不打包源码）
- `.env*`、`*.key`、`*.pem`、`*secret*`、`*credential*` 永久屏蔽，防止泄露密钥

### 斜杠命令
| 命令 | 说明 |
| --- | --- |
| `/status` | 本地快查当前分支、所有本地分支、Worktree 与工作区状态（**零 API 消耗**） |
| `/compact` | 本地折叠历史 diff 与 `@` 引用；若上下文仍超 40% 可选调用 API 摘要压缩 |
| `/clear` | 清空当前对话历史 |
| `/help` | 查看帮助 |
| `/exit` | 优雅退出（也可按 `Ctrl+D` 或 `Ctrl+C`） |

---

## 更新与常见问题

### 1. 以后怎么更新到最新版？
因为是 `-e` 可编辑模式安装，回到 `mori` 目录拉取代码即可立刻生效：
```powershell
cd D:\Tools\mori
git pull
```
（如果某次更新改动了依赖，再补跑一行 `uv tool install -e . --force` 或 `pip install -e .`。）

### 2. 敲 `mori` 提示「找不到命令」怎么办？
- 使用 `uv` 安装的：运行 `uv tool update-shell` 后重开终端。
- 使用 `pip` 安装的：把 Python 的 `Scripts` 目录加入系统 `PATH`，或临时用 `python -m mori.main` 启动。

### 3. 运行测试与卸载
```powershell
# 运行自动化测试
pytest -v

# 卸载（按你的安装方式二选一）
uv tool uninstall mori
pip uninstall mori
```
