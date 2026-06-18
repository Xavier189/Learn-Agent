# Claude Code venv 环境搭建与启动脚本

> 日期：2026-05-18
> 目标：为 claude_test_tool 工作区搭建独立 venv，配置 MiMo API，实现不依赖 VSCode 的 Claude Code 启动方式

---

## 1. 背景

designAgent 的 codegen 阶段需要 Claude Code 作为 AI IDE 后端，在 `D:\Workspace\Projects\Test\claude_test_tool` 工作区运行。该工作区有：
- `CLAUDE.md` — Claude Code 的规则文件
- `artifacts/` — evidence.json 和生成脚本存放目录
- `.vscode/settings.json` — 环境变量配置（ANTHROPIC_BASE_URL / API_KEY / MODEL）

问题：环境变量只在 VSCode 终端中生效，设计要求**不打开 VSCode** 也能运行。

## 2. venv 搭建过程

### 2.1 创建 venv

```powershell
cd "D:\Workspace\Projects\Test\claude_test_tool"
python -m venv .venv312
```

> 注意：最初尝试在 code-generate-workflow 工作区创建 `.venv312_new`，但 pip 安装到系统 Python 而非 venv 中，导致 playwright 等包找不到。

### 2.2 安装依赖

关键教训：**必须用 venv 内的 pip.exe**，否则装到系统 Python。

```powershell
# 错误方式（装到系统 Python）
pip install -r requirements_312_new.txt

# 正确方式
"D:\Workspace\Projects\Test\claude_test_tool\.venv312\Scripts\pip.exe" install playwright anthropic pydantic aiohttp ddddocr opencv-python onnxruntime mcp google-genai openai ollama groq bubus cdp-use browser-use-sdk lxml beautifulsoup4 markdownify inquirerpy python-dotenv pyyaml pyotp cryptography jsonschema reportlab python-docx pypdf uvicorn starlette sse-starlette httpx pyee rich requests-oauthlib pydantic-settings google-auth google-auth-oauthlib google-auth-httplib2 google-api-core google-api-python-client googleapis-common-protos tenacity psutil click colorama cloudpickle backoff attrs annotated-types cffi certifi numpy pillow packaging pygments pywin32 portalocker
```

### 2.3 安装 Chromium 浏览器驱动

```powershell
"D:\Workspace\Projects\Test\claude_test_tool\.venv312\Scripts\playwright.exe" install chromium
```

> Playwright 复用了系统已有的 `C:\Users\liuguoxuan.3\AppData\Local\ms-playwright` 缓存。

### 2.4 验证

```powershell
"D:\Workspace\Projects\Test\claude_test_tool\.venv312\Scripts\python.exe" -c "import playwright; import anthropic; import ddddocr; from playwright.async_api import async_playwright; print('all deps ok')"
# 输出: all deps ok
```

## 3. 启动脚本

### 3.1 .vscode/settings.json 的局限

```json
{
  "terminal.integrated.env.windows": {
    "ANTHROPIC_BASE_URL": "https://token-plan-cn.xiaomimimo.com/anthropic",
    "ANTHROPIC_MODEL": "mimo-v2.5-pro",
    "ANTHROPIC_API_KEY": "tp-c62z6aap7kr6yj2hzl47ifnfnfp91y23c31m8jbz0ui3bjmc"
  }
}
```

这些环境变量**只在 VSCode 集成终端中生效**，直接在系统 PowerShell 运行 `claude -p` 会缺少变量。

### 3.2 PowerShell 启动脚本

创建了 `run-claude-codegen.ps1`：

```powershell
$env:ANTHROPIC_BASE_URL = "https://token-plan-cn.xiaomimimo.com/anthropic"
$env:ANTHROPIC_MODEL = "mimo-v2.5-pro"
$env:ANTHROPIC_API_KEY = "tp-c62z6aap7kr6yj2hzl47ifnfnfp91y23c31m8jbz0ui3bjmc"

$query = $args -join ' '
claude -p $query --model mimo-v2.5-pro --max-turns 20 --permission-mode bypassPermissions
```

### 3.3 bat 脚本的坑

尝试过 `.bat` 脚本，遇到多个问题：
- `%%*` 在 cmd 中转义复杂
- `%PROMPT%` 被 cmd 提前展开为系统变量（`$P$G`）
- Python `write_text` 写 `%` 字符时被 cmd 解析
- PowerShell 调 bat 时中文参数传递不可靠

**结论：PowerShell 环境下用 `.ps1` 脚本更可靠。**

## 4. 自定义子代理配置（推荐）

Claude Code 支持在 `.claude/agents/` 目录下定义自定义子代理，预设模型、工具权限、系统提示词。这样 `claude -p` 调用时无需每次传 `--model --permission-mode` 等参数。

### 4.1 codegen 代理定义

文件路径：`.claude/agents/codegen.md`

```markdown
---
name: codegen
description: designAgent 固化脚本生成器 — 读取 evidence.json，按规则生成 Playwright 脚本并测试迭代
model: mimo-v2.5-pro
allowed-tools: Bash, Read, Edit, Write, Glob, Grep
permission-mode: bypassPermissions
---

# 角色
你是 designAgent 的 codegen 后端。读取浏览器探索证据（evidence），按规则生成 Playwright 固化脚本，自动测试，失败则修复，直到通过。
# 隔离规则（硬约束）
- 只在 artifacts/ 目录下写入文件
- 禁止修改 src/designAgent/ 下任何 .py 文件
- 禁止修改 browser-use/ 下任何文件
- 失败修复时只改 codegen_sandbox/ 下的脚本
- 脚本反复失败（5轮）则标记失败并停止
# 生成流程
...（同 CLAUDE.md 内容）
```

YAML 前置数据中：
- `model` → 预设模型，启动命令无需 `--model`
- `allowed-tools` → 预设可用工具
- `permission-mode: bypassPermissions` → 预设免授权，启动命令无需 `--permission-mode`

### 4.2 与 CLAUDE.md 的关系

- **CLAUDE.md**：项目级规则文件，所有 Claude Code 会话自动读取
- **codegen.md**：专用代理定义，只在 `@codegen` 触发时生效

两者内容有重叠（角色和规则），但分工不同：
- CLAUDE.md 是全局规则，任何 Claude Code 会话都会遵守
- codegen.md 是专用代理，通过 `@codegen` 触发时自带模型和权限配置

### 4.3 启动命令简化

**之前**（每次传大量参数）：
```powershell
claude -p $query --model mimo-v2.5-pro --max-turns 20 --permission-mode bypassPermissions
```

**现在**（配置内置于代理定义）：
```powershell
claude -p "@codegen $query" --max-turns 20
```

`@codegen` 触发专用代理，模型和权限由代理定义文件控制，启动命令只剩 `--max-turns` 一个参数。

## 4.4 --allowedTools / --permission-mode 参数

`claude -p` 非交互模式下，Claude Code 执行写文件、运行命令等操作时需要人工授权批准，但 `-p` 模式无法交互批准，导致流程卡住退出。

**解决方案：用 `--allowedTools` 参数预先批准工具权限。**

```powershell
claude -p --model mimo-v2.5-pro --max-turns 20 --allowedTools "Bash(*) Read Edit Write" "query"
```

- `Bash(*)` — 允许执行任意 bash 命令（包括 python、pip 等）
- `Read` — 允许读文件
- `Edit` — 允许编辑文件
- `Write` — 允许写新文件

**踩坑**：不加 `--allowedTools` 时，Claude Code 在需要写入 `artifacts` 目录时请求授权，`-p` 模式无法批准，直接退出并输出"需要授权"信息。

更简洁的替代：`--permission-mode bypassPermissions`，跳过所有权限确认，无需逐个指定工具名。

## 4.1 输出可见性（踩坑）

`claude -p` 默认行为：**执行完所有 agentic 循环后，才一次性输出最终结果**。中间过程（读文件、执行命令、开浏览器等）全部静默。这是 `-p` 模式的设计，不是 bug。

尝试过的方案：
- `--output-format stream-json --verbose`：能实时看到每步 JSON 输出，但 **会影响同一终端内其他 Claude Code 工作区的输出格式**，且 JSON 输出不易阅读
- `--verbose` 单独使用：在 `-p` 模式下不够，仍需搭配 `stream-json`

**当前策略**：保持默认 `text` 输出格式，接受 `-p` 模式下中间过程不可见。需要观察过程时，改用交互模式（去掉 `-p`）。

## 5. 运行方式

```powershell
cd "D:\Workspace\Projects\Test\claude_test_tool"
.\run-claude-codegen.ps1 "按 CLAUDE.md 规则，读取 evidence.json，生成 Playwright 固化脚本并测试"
```

### 查看输出

- **终端直接看**：`claude -p` 模式默认输出到终端
- **终端+保存文件**：`.\run-claude-codegen.ps1 "..." 2>&1 | Tee-Object -FilePath "codegen-result.txt"`
- **只保存文件**：`.\run-claude-codegen.ps1 "..." > codegen-result.txt 2>&1`
- **交互模式**（去掉 `-p`，手动输入任务）：
  ```powershell
  $env:ANTHROPIC_BASE_URL = "https://token-plan-cn.xiaomimimo.com/anthropic"
  $env:ANTHROPIC_API_KEY = "tp-c62z6aap7kr6yj2hzl47ifnfnfp91y23c31m8jbz0ui3bjmc"
  claude --model mimo-v2.5-pro --max-turns 20
  ```

