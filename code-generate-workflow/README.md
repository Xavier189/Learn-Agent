# code-generate-workflow

> 零侵入 AI 浏览器自动化框架 —— 自然语言描述流程 → Agent 探索执行 → 证据采集 → 固化为可复用 Playwright 脚本。

---

## 项目简介

本项目是一个**「探索→固化」双阶段浏览器自动化框架**，核心思路：

1. **探索阶段**：用 LLM 驱动的 browser-use Agent 在真实浏览器中完成用户任务，全程采集操作证据（截图、SoM 标注、DOM、操作序列）
2. **固化阶段**：将探索期证据交给代码生成引擎（LLM / Claude Code CLI），产出可移植、可重复执行的 Playwright 脚本

**核心价值**：

| 探索期（学徒模式） | 固化期（SOP 模式） |
|---|---|
| LLM 实时决策，容错灵活 | 纯 Playwright，确定性可重复 |
| 慢（每步调 LLM） | 快（零 LLM 调用） |
| 依赖 browser-use | 零依赖，可移植 |

---

## 目录结构

```
code-generate-workflow/
├── src/                         # 核心源码
│   ├── designAgent/             # 主模块：探索→固化双阶段引擎
│   │   ├── run.py               # CLI 入口 + 主编排器
│   │   ├── schemas.py           # Pydantic 契约（跨模块数据模型）
│   │   ├── config_loader.py     # YAML 配置加载 + 凭据解析
│   │   ├── llm_factory.py       # 统一 LLM 客户端构造
│   │   ├── config/              # 任务配置文件（jd_login.yaml, clourge.yaml, ...）
│   │   ├── planner/             # NL → Plan 任务拆分
│   │   ├── executor/            # 探索期执行（perceive → run → verify）
│   │   ├── codegen/             # 固化期代码生成（LLM 合成 / Claude Code CLI）
│   │   ├── tools/               # 工具集（VLM 验证码识别等）
│   │   ├── memory/              # 持久化（plan.json / state.json）
│   │   ├── artifacts/           # 运行产物（每次 flow 一个目录）
│   │   └── tests/               # 测试
│   ├── autoResearch/            # 早期探索实验（browser-use 回调落盘）
│   └── loginWithPrompt/         # 简单登录脚本（browser-use 直用）
├── browser-use/                 # browser-use 本地适配版（基于 browser-use/browser-use 修改）
├── ocr/                         # 验证码识别（早期 ddddocr 方案，已被 VLM 替代）
├── docs/                        # 设计文档 + 探索经验
├── research/                    # 调研记录
├── .env                         # 环境变量（API Key 等，不入库）
├── .venv312_new/                # Python 3.12 虚拟环境
├── requirements_312_new.txt     # Python 依赖
└── run-claude.bat               # Claude Code 启动脚本
```

---

## 快速开始

### 1. 环境准备

```bash
# 创建虚拟环境（Python 3.12）
python -m venv .venv312_new
.venv312_new\Scripts\activate     # Windows

# 安装依赖
pip install -r requirements_312_new.txt

# 安装 Playwright 浏览器
playwright install chromium
```

### 2. 配置环境变量

在项目根目录创建 `.env` 文件：

```bash
# LLM 配置（通义千问 / DashScope）
DASHSCOPE_API_KEY=sk-xxx
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
DASHSCOPE_MODEL=qwen3.6-plus
DASHSCOPE_VLM_MODEL=doubao-seed-2.0-pro   # VLM（验收/裁判/验证码）

# 业务系统凭据（按需配置）
JD_YXKA_USERNAME=xxx
JD_YXKA_PASSWORD=xxx
CLOURGE_USERNAME=zwtest7
CLOURGE_PASSWORD=Cuishou1!

# Claude Code 工作区（codegen_mode=claude_code 时需要）
CLAUDE_CODE_WORKSPACE=D:\Workspace\Projects\Test\claude_test_tool
```

### 3. 配置 hosts（部分系统需要）

```bash
# 京东言犀
172.23.68.1 yxka-open.jd.com

# 催收系统
172.23.68.1 clourge.jd.com
```

### 4. 运行

```bash
# 方式一：通过配置文件运行
python -m src.designAgent.run --config jd_login
python -m src.designAgent.run --config clourge

# 方式二：通过自然语言 prompt 运行
python -m src.designAgent.run \
    --prompt "登录言犀并进入工作台首页" \
    --url    https://yxka-open.jd.com/signin

# 断点续跑（从上次中断处恢复）
python -m src.designAgent.run --resume <flow_id>
```

---

## 核心架构

```
用户 prompt + start_url
        │
   ┌────▼────┐
   │ planner │  NL → Plan（subtask 列表）
   └────┬────┘
        │  逐 subtask 循环
   ┌────▼──────────────────────────────────────┐
   │  1. perceive   → 截图 + SoM + DOM 采集    │
   │  2. som_runner → browser-use Agent 执行    │
   │  3. verify     → VLM 验收是否完成          │
   │  4. 同步 evidence 到 Claude Code 工作区    │
   └────┬──────────────────────────────────────┘
        │  所有 subtask 通过
   ┌────▼──────────────────────────────────────┐
   │  codegen（二选一）：                        │
   │  ├─ LLM 模式：synthesizer → replayer → judge │
   │  └─ Claude Code 模式：调 claude -p CLI      │
   │  产出：flows/steps/<NN>_<slug>.py          │
   │  最终：flow_writer → main.py              │
   └───────────────────────────────────────────┘
```

---

## 环境变量一览

| 变量 | 用途 | 必填 |
|------|------|------|
| `DASHSCOPE_API_KEY` | LLM API 密钥 | 是 |
| `DASHSCOPE_BASE_URL` | LLM API 地址 | 是 |
| `DASHSCOPE_MODEL` | 探索期 LLM 模型 | 是 |
| `DASHSCOPE_VLM_MODEL` | VLM 模型（验收/裁判/验证码） | 否 |
| `CAPTCHA_VLM_API_KEY` | 验证码专用 VLM（可独立配置） | 否 |
| `CAPTCHA_VLM_BASE_URL` | 验证码专用 VLM 地址 | 否 |
| `CAPTCHA_VLM_MODEL` | 验证码专用 VLM 模型 | 否 |
| `CLAUDE_CODE_WORKSPACE` | Claude Code 工作区路径 | codegen_mode=claude_code 时 |
| `ANTHROPIC_BASE_URL` | Claude API 地址（从 DASHSCOPE 映射） | codegen_mode=claude_code 时 |
| `ANTHROPIC_API_KEY` | Claude API 密钥（从 DASHSCOPE 映射） | codegen_mode=claude_code 时 |
| `DESIGNAGENT_HANG_DUMP` | 卡死 dump 间隔秒数（0=禁用） | 否 |

---

## 配置文件格式

任务配置文件位于 `src/designAgent/config/`，支持简写引用（如 `jd_login` 自动解析为 `jd_login.yaml`）：

```yaml
flow_id: jd_yxka
start_url: https://yxka-open.jd.com/signin

goal: |
  完成登录操作...

credentials:
  username_env: JD_YXKA_USERNAME    # 引用 .env 中的环境变量名
  password_env: JD_YXKA_PASSWORD

tools:
  - captcha_solver

constraints:
  max_steps_per_subtask: 30
  headless: false
  codegen_mode: claude_code          # llm 或 claude_code
```

凭据**绝不**直接写在 YAML 中，统一通过 `credentials` 引用 `.env` 环境变量。

---

## 重要注意事项：硬编码绝对路径

项目中存在以下硬编码绝对路径，部署或迁移时需注意修改：

### Chrome 浏览器路径

文件：`src/designAgent/codegen/replayer_subprocess.py`（第 54-56 行）

```python
candidates = [
    r'C:\Program Files\Google\Chrome\Application\chrome.exe',
    r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
    os.path.expandvars(r'%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe'),
]
```

程序会按顺序尝试这些路径，找到第一个存在的即使用。如果 Chrome 安装在其他位置，需要在此处添加对应路径。

### Claude Code 工作区路径

文件：`src/designAgent/run.py`（第 110 行、第 185 行）、`src/designAgent/test_claude_code.py`（第 37 行）

```python
Path(os.getenv(
    "CLAUDE_CODE_WORKSPACE",
    r"D:\Workspace\Projects\Test\claude_test_tool",
))
```

这是 Claude Code 代码生成模式的工作区默认值。**优先通过环境变量 `CLAUDE_CODE_WORKSPACE` 覆盖**，不建议依赖默认值。

> 建议：将所有硬编码路径提取到 `system.yaml` 或 `.env` 中统一管理，避免部署时遗漏修改。

---

## 设计文档索引

| 文档 | 说明 |
|------|------|
| `docs/DESIGN.md` | 系统设计书（架构、数据模型、模块详解） |
| `docs/DESIGN-AIIDE-CODEGEN.md` | Claude Code 作为 codegen 后端的设计 |
| `docs/项目结构.md` | 完整目录结构与模块说明 |
| `docs/workflow.md` | 工作流文档 |
| `docs/plan.md` | 项目计划 |
| `创新项目文档.md` | 项目背景、商业价值、落地路径 |
| `docs/探索经验/` | 18+ 篇问题排查与经验总结 |
| `docs/主进程和claudecode协同架构设计/` | Claude Code 协同架构设计 |

---

