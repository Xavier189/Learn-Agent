# designAgent 系统设计书

## 1. 概述

designAgent 是一个 **「探索→固化」双阶段浏览器自动化框架**。核心思路：

1. **探索阶段**：用 LLM 驱动的 browser-use Agent 在真实浏览器中完成用户任务，同时全程采集证据（截图、DOM、操作序列）
2. **固化阶段**：将探索期的证据喂给 LLM 合成纯 Playwright 脚本，再在独立沙箱里回放验证，最终产出可移植、可重复执行的自动化代码

### 核心价值

| 探索期 | 固化期 |
|--------|--------|
| LLM 实时决策，容错灵活 | 纯 Playwright，确定性可重复 |
| 慢（每步调 LLM） | 快（无 LLM 调用） |
| 依赖 browser-use | 零依赖，可移植 |

## 2. 系统架构

```
┌─────────────────────────────────────────────────────────────┐
│                        run.py (编排器)                        │
│  CLI 入口 → 初始化 BrowserSession → 逐 subtask 循环            │
└──────┬──────────┬──────────┬──────────┬──────────┬──────────┘
       │          │          │          │          │
  ┌────▼───┐ ┌───▼────┐ ┌──▼───┐ ┌───▼────┐ ┌───▼────┐
  │planner │ │perceiver│ │som   │ │verifier│ │codegen │
  │NL→Plan │ │感知采集  │ │runner│ │VLM验收 │ │合成+裁判│
  └────────┘ └────────┘ └──────┘ └────────┘ └────────┘
       │                                          │
  ┌────▼──────────────────┐              ┌────────▼────────┐
  │   schemas.py (契约)    │              │  memory/store   │
  │   Plan/Subtask/Evidence│              │  plan+state落盘  │
  └───────────────────────┘              └─────────────────┘
       │
  ┌────▼──────────────────────────────────────────┐
  │            llm_factory (统一 LLM 构造)           │
  │   DASHSCOPE_API_KEY / BASE_URL / MODEL         │
  └────────────────────────────────────────────────┘
```

## 3. 目录结构

```
src/designAgent/
├── run.py              # 主入口，编排整个流程
├── schemas.py          # Pydantic 契约（所有跨模块数据模型）
├── llm_factory.py      # 统一 LLM 客户端构造
├── config_loader.py    # YAML 配置加载 + 凭据解析
│
├── config/             # 任务配置文件
│   └── jd_login.yaml   # 京东言犀登录示例
│
├── planner/            # 任务拆分
│   ├── planner.py      # NL prompt → Plan (subtask 列表)
│   └── prompts/
│       └── planner_system.md
│
├── executor/           # 探索期执行
│   ├── perceiver.py    # 页面感知：截图+SoM标注+DOM采集
│   ├── som_runner.py   # browser-use Agent 执行 + 证据落盘
│   ├── verifier.py     # VLM 验收：看截图裁决 subtask 是否完成
│   └── prompts/
│       └── som_system.md
│
├── codegen/            # 固化期代码生成
│   ├── synthesizer.py  # LLM 合成 Playwright 脚本
│   ├── replayer.py     # 独立沙箱回放脚本
│   ├── judge.py        # VLM 裁判回放结果
│   ├── locator_resolver.py  # SoM索引→Playwright locator
│   ├── action_translator.py # browser-use action→代码行
│   ├── flow_writer.py  # step文件→main.py串联
│   └── prompts/
│       └── synth_system.md
│
├── tools/              # 工具集
│   ├── captcha.py      # VLM 验证码识别
│   └── captcha_tool.py # ddddocr 验证码识别（备用）
│
├── memory/             # 持久化
│   └── store.py        # plan.json / state.json 读写
│
├── prompts/            # 共享 prompt（预留）
│   └── .gitkeep
│
├── artifacts/          # 运行产物（每次flow一个目录）
│   └── <flow_id>/
│       ├── config.yaml     # 配置快照
│       ├── plan.json       # 任务拆分（不可变）
│       ├── state.json      # 运行状态（可变）
│       ├── subtasks/       # 探索期证据
│       │   └── T01/steps/001/
│       │       ├── screenshot.png
│       │       ├── screenshot_som.png
│       │       ├── selector_map.json
│       │       ├── outer_html.html
│       │       ├── ax_tree.json
│       │       └── llm_dom.txt
│       ├── codegen_sandbox/  # 固化期中间产物
│       └── flows/steps/      # 最终固化脚本
│           ├── 01_登录.py
│           └── 02_进入工作台.py
│
└── tests/              # 测试
```

## 4. 核心数据模型 (schemas.py)

### 4.1 任务模型

```
FlowConfig (YAML配置)
  ├── flow_id, start_url, goal
  ├── credentials: CredentialsRef (env变量引用，不存明文)
  ├── tools: [captcha_solver, ...]
  └── constraints: FlowConstraints

Plan (planner输出，不可变)
  ├── flow_id, user_prompt, start_url
  └── subtasks: [Subtask]

Subtask
  ├── id (T01, T02, ...), goal
  ├── preconditions, verify: VerifyHint
  ├── max_steps, retries
  ├── status: pending|running|passed|failed|skipped
  ├── final_url, failure_reason
  └── codegen_passed: bool  ← 固化通过标记
```

### 4.2 证据模型

```
SubtaskEvidence (探索期完整证据 → evidence.json)
  ├── subtask_id, goal, preconditions, success_signal
  ├── start_url, final_url, sensitive_keys
  └── steps: [StepEvidence]
        ├── actions: [ActionEvidence]  ← 每个action的名称/参数/目标元素
        ├── pre_screenshot_path, pre_screenshot_som_path
        ├── pre_dom_summary_path, pre_outer_html_path
        ├── selector_map_path
        ├── state_url_before/after, state_title_before/after
        └── llm_thought, llm_eval
```

### 4.3 回放/裁判模型

```
ReplayReport (沙箱回放结果)
  ├── run_succeeded, traceback
  ├── final_url, final_title
  ├── final_screenshot_path, storage_state_path
  └── duration_seconds

JudgeVerdict (VLM裁判判决)
  ├── passed: bool
  └── reason: str
```

### 4.4 运行状态

```
FlowState (state.json，可变)
  ├── flow_id, plan_path
  ├── subtasks: [Subtask]  ← 运行期持续更新 status/final_url
  └── last_known_url, updated_at
```

## 5. 主流程 (run.py)

### 5.1 启动方式

```bash
# 新建flow
python -m src.designAgent.run --config jd_login

# 断点续跑
python -m src.designAgent.run --resume 20260429_104431_jd_login_yxka
```

### 5.2 流程图

```
CLI → run_flow()
  │
  ├──[resume?]── 是 → 从 artifacts 恢复 plan + state + config
  │              否 → planner 拆分 Plan → 保存 plan.json + state.json
  │
  ├── 初始化 BrowserSession (CDP连接本地Chromium)
  ├── 导航到 start_url
  │
  └── 逐 subtask 循环:
       │
       ├── [skip?] status=passed 且 codegen_passed=True → 跳过
       │   否则 status=passed 但 codegen_passed=False → 重置为pending，重跑
       │
       ├── [idx>1] relogin: 沙箱跑T01固化脚本 → cookies注入 → 导航到已登录首页
       │
       ├── perceive: 采一帧SoM图（截图+DOM+标注）
       │
       ├── run_subtask_with_som: browser-use Agent执行
       │   ├── monkey-patch take_screenshot → 每步自动采SoM帧
       │   ├── 落盘 StepEvidence → evidence.json
       │   └── 返回 ExecutionResult
       │
       ├── verify_subtask: VLM看截图验收
       │   ├── 不通过 → 标记failed，break
       │   └── 通过 → 标记passed
       │
       └── codegen (最多3轮):
            ├── synth_step_code: LLM合成Playwright脚本
            ├── replay_in_sandbox: 独立沙箱回放
            ├── judge_replay: VLM裁判回放结果
            │   ├── 通过 → 拷贝脚本到steps/，标记codegen_passed=True
            │   └── 不通过 → 用失败上下文重试
            └── 3轮全失败 → 记录到codegen_failures，继续下一个subtask
```

### 5.3 Resume 断点续跑逻辑

- 已 `passed + codegen_passed` 的 subtask 跳过
- 已 `passed` 但未 `codegen_passed` 的 subtask 重置为 pending，重新跑
- 每个 subtask 状态变化即时写入 `state.json`，崩溃后可恢复

### 5.4 Relogin 登录态重建（idx > 1 时）

1. 沙箱跑 T01 固化脚本（独立 Playwright 浏览器）→ 拿到 storage_state（cookies）
2. 通过 CDP `Network.setCookie` 注入到探索期 BrowserSession
3. 导航到 `report.final_url`（T01的最终URL，即已登录首页），而非 `plan.start_url`（登录页）

## 6. 模块详解

### 6.1 planner — NL→Plan

- 输入：用户自然语言描述 + start_url
- 输出：`Plan`（含多个 `Subtask`，每个有 goal / preconditions / VerifyHint）
- 实现：调 LLM（system prompt 在 `planner_system.md`），解析 JSON 返回
- 强制回填 `flow_id` / `user_prompt` / `start_url`，防止 LLM 篡改

### 6.2 perceiver — 页面感知

- 复用 `autoResearch.labE00.capture`
- 产出：screenshot + screenshot_som + selector_map + outer_html + ax_tree + llm_dom + meta
- 落盘路径：`artifacts/<flow_id>/subtasks/T01/steps/001/`

### 6.3 som_runner — browser-use Agent 执行

- 核心：monkey-patch `browser_session.take_screenshot`，让 browser-use Agent 每步自动走 perceive 采帧
- 构造 Agent task 文本：`goal + 完成信号 + 凭据占位符列表`
- 执行完毕后从 Agent history 提取证据 → 落盘 `evidence.json`
- SoM 截图作为 Agent 的视觉输入，增强元素定位精度

### 6.4 verifier — VLM 验收

- 输入：Subtask 上下文（goal / preconditions / success_signal）+ 当前页面证据（URL / Title / DOM / 截图）
- 输出：`(passed: bool, reason: str)`
- 实现：VLM 直接看截图裁决，不再做硬性 URL/文本匹配
- 模型：优先 `DASHSCOPE_VLM_MODEL`，回退 `DASHSCOPE_MODEL`

### 6.5 codegen — 代码生成流水线

**synthesizer.py** — LLM 合成脚本
- 输入：SubtaskEvidence + 失败上下文（可选）
- 输出：Python 源码，唯一接口 `async def run(page: Page, env: dict[str, str])`
- 关键：secret 占位符 `<secret>KEY</secret>` 翻译为 `env['KEY']`
- system prompt 在 `synth_system.md`

**replayer.py** — 沙箱回放
- 每次回放新建独立 Playwright 浏览器，不复用探索期 BrowserSession
- 支持 `storage_state_in`（继承登录态）和 `storage_state_out`（dump 给下一 subtask）
- `page_run_timeout` 控制超时

**judge.py** — VLM 裁判
- 脚本抛异常 → 直接 fail
- 否则 VLM 看终态截图 + URL/Title，对照 goal + success_signal 判定

**locator_resolver.py** — SoM 索引→Playwright locator
- 优先级：AX role+name > 可见文本 > placeholder > label > id/data-testid > xpath

**action_translator.py** — browser-use action→Playwright 代码行

**flow_writer.py** — step 文件串联成 main.py

### 6.6 tools — 工具集

**captcha.py** — VLM 验证码识别
- 输入：整页截图路径
- 输出：验证码答案字符串
- 支持：字符验证码、算式验证码、文字描述题
- 模型：优先 `CAPTCHA_VLM_MODEL`，回退 `DASHSCOPE_MODEL`

### 6.7 config_loader — 配置加载

- 简写支持：`jd_login` → `config/jd_login.yaml`
- 凭据不存明文：YAML 里只写 env 变量名，运行时从 `.env` 读取
- 启动时校验 env 变量是否存在，早失败

### 6.8 llm_factory — 统一 LLM 构造

- 环境变量：`DASHSCOPE_API_KEY` / `DASHSCOPE_BASE_URL` / `DASHSCOPE_MODEL`
- 默认模型：`qwen3.6-plus`
- 所有模块统一从此处拿 LLM 实例

### 6.9 memory/store — 持久化

- `plan.json`：planner 输出，不可变
- `state.json`：运行状态，每次 subtask 变化即时写入
- `config.yaml`：配置快照（resume 时从 artifacts 恢复）

## 7. 外部依赖

| 依赖 | 用途 |
|------|------|
| browser-use (editable) | 探索期 Agent 框架、BrowserSession、CDP 连接 |
| playwright | 固化期沙箱回放、页面操作 |
| pydantic v2 | 数据模型、校验 |
| pyyaml | 配置加载 |
| python-dotenv | .env 读取 |
| httpx / openai | LLM API 调用 |
| faulthandler | 卡死诊断 |

## 8. 环境变量

```bash
# LLM 配置
DASHSCOPE_API_KEY=sk-xxx
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
DASHSCOPE_MODEL=qwen3.6-plus
DASHSCOPE_VLM_MODEL=doubao-seed-2.0-pro   # VLM（验收/裁判/验证码）

# 凭据（配置文件通过 env 名引用）
JD_YXKA_USERNAME=xxx
JD_YXKA_PASSWORD=xxx

# 调试
DESIGNAGENT_HANG_DUMP=120   # 卡死dump间隔秒数，0=禁用
```