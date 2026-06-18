# designAgent · 设计框架 v0.1

> 用户输入一段「描述大致操作流程」的 prompt → Agent 拆解任务 → 用 browser-use（SoM 定位）逐步探索执行 → 成功的子任务**固化为 Playwright 脚本** → 直到全流程跑通并产出可回放的脚本集合。

---

## 0. 目标与非目标

### 目标
1. **自然语言驱动**：用户只描述「我要做什么」，不用写选择器、不用写 xpath、不用调 prompt。
2. **任务拆解 + 在线探索**：agent 把高层意图拆成可独立验证的子任务（subtask），交给 browser-use 探索式执行。
3. **SoM 元素定位**：在 [`src/autoResearch/labE00/visualize_som.py`](../autoResearch/labE00/visualize_som.py) 已跑通的能力上，给 LLM 喂带编号的截图 + 简化 DOM，让 LLM 按编号选元素。
4. **执行成功 → 固化为代码**：成功的子任务，从 history 里抽取确定性动作序列，生成 [`Playwright`](https://playwright.dev/python/) Python 脚本（确定性回放）。
5. **逐步推进**：固化一个子任务才进下一个；失败则回退/重探索/向用户求助。
6. **可回放**：任务全部跑通后，得到 `flows/<flow_id>/main.py` 一键复现。

### 非目标（v0.1 先不做）
- 跨域/多 tab 复杂事务（先聚焦单流程线）
- 自动错误恢复树（失败时仅回退 + 报告，不做自动 patch）
- 自然语言 → 通用 DSL（先不抽象 DSL，固化目标只有 Playwright）
- 大规模并行（单线程串行）

---

## 1. 总体架构

```
                    ┌──────────────────────────────────────────┐
                    │             User Prompt (NL)             │
                    │  「登录言犀 → 进入工作台 → 创建一个数字人」 │
                    └──────────────────┬───────────────────────┘
                                       │
                                       ▼
                    ┌──────────────────────────────────────────┐
                    │  Planner (LLM)                           │
                    │  生成 Plan：subtask[] + 验收条件 verify_*  │
                    └──────────────────┬───────────────────────┘
                                       │  for each subtask
                                       ▼
        ┌────────────────────────────────────────────────────────────┐
        │ Executor (per subtask)                                     │
        │                                                            │
        │  ┌─ Perceiver ─────────────────────────────────────────┐   │
        │  │  capture: dom_state + screenshot + selector_map +   │   │
        │  │           SoM 标注图  (复用 labE00 capture/visualize)│   │
        │  └────────────────┬────────────────────────────────────┘   │
        │                   ▼                                        │
        │  ┌─ browser-use Agent (LLM loop) ──────────────────────┐   │
        │  │  - system prompt 注入 SoM 使用规则                    │   │
        │  │  - 用户消息 = subtask.goal + verify 条件              │   │
        │  │  - 视觉输入 = SoM 截图（替换 browser-use 默认纯净图）  │   │
        │  │  - 输出 = action[] (click/type/scroll/...)           │   │
        │  └────────────────┬────────────────────────────────────┘   │
        │                   ▼                                        │
        │  ┌─ Verifier ──────────────────────────────────────────┐   │
        │  │  跑 verify_* 断言（URL/可见文本/特定元素存在）         │   │
        │  └────────────────┬────────────────────────────────────┘   │
        │                   ▼                                        │
        │             pass? ── no ──► retry / ask user / abort       │
        │                   │                                        │
        │                  yes                                       │
        └───────────────────┼────────────────────────────────────────┘
                            ▼
                ┌────────────────────────────────────┐
                │ Codegen                            │
                │  history.json + locator 决议       │
                │  → flows/<flow>/steps/NN_xxx.py    │
                │  (Playwright 函数 + locator 注释)  │
                └─────────────────┬──────────────────┘
                                  ▼
                ┌────────────────────────────────────┐
                │ Memory                             │
                │  追加 subtask 状态 / 锁定 page 快照  │
                │  下一 subtask 起步点 = 当前页面状态  │
                └─────────────────┬──────────────────┘
                                  ▼
                          下一个 subtask
                                  ▼
                ┌────────────────────────────────────┐
                │ 全部 pass → 拼装 main.py 一键回放    │
                └────────────────────────────────────┘
```

---

## 2. 数据流（核心契约）

所有跨模块对象走 [`schemas.py`](schemas.py) 的 Pydantic 模型，禁止裸 dict 飞来飞去。

### 2.1 Plan
```
Plan
├── flow_id: str            # 一次完整任务的 ID（=artifacts 子目录名）
├── user_prompt: str        # 原始用户输入
├── subtasks: list[Subtask]
└── created_at: datetime
```

### 2.2 Subtask
```
Subtask
├── id: str                 # T01 / T02 ...
├── goal: str               # 自然语言子目标，"打开登录页并完成账号密码登录"
├── preconditions: list[str]# 期望的起始状态，"已在 https://yxka-open.jd.com/signin"
├── verify: VerifySpec      # 验收条件（机器可判定）
│   ├── url_contains: str | None
│   ├── visible_texts: list[str]
│   ├── element_present: list[str]   # 用语义关键词，不是 selector
│   └── custom_js: str | None        # 兜底 JS 表达式 → bool
├── max_steps: int = 25
├── retries: int = 2
└── status: Literal["pending","running","passed","failed","skipped"]
```

### 2.3 ExecutionResult
```
ExecutionResult
├── subtask_id: str
├── status: "passed" | "failed"
├── steps: list[StepRecord]    # 来自 browser-use AgentHistoryList
├── final_url: str
├── screenshots: list[Path]    # 含 SoM 标注版
├── som_snapshots: list[Path]  # 给 LLM 看过的图（debug 用）
└── failure_reason: str | None
```

### 2.4 LocatorDecision（codegen 关键）
每一个被 LLM 选中的 [index]，在固化时都要决议出一个**稳定的、人能读的 Playwright locator**。
```
LocatorDecision
├── step_index: int
├── element_index_in_som: int     # SoM 编号
├── chosen_locator: str           # 'page.get_by_role("button", name="登录")'
├── fallback_xpath: str           # 'xpath=html/body/.../button[2]'
├── confidence: Literal["high","medium","low"]
└── reasoning: str                # 选这个 locator 的理由（来自规则/AX）
```

> 决议优先级（[`codegen/locator_resolver.py`](codegen/locator_resolver.py)）：
> 1. **AX role + name** → `get_by_role("button", name="登录")`
> 2. **可见文本** → `get_by_text("登录")`
> 3. **placeholder** → `get_by_placeholder("用户名")`
> 4. **id/data-testid** → `locator("#username")`
> 5. **xpath fallback**（最不稳，加 `# TODO: 加固` 注释）

---

## 3. 模块拆分

```
src/designAgent/
├── DESIGN.md                  ← 本文件
├── README.md                  ← 快速上手 / 运行命令
├── __init__.py
├── run.py                     ← 入口 CLI
│
├── schemas.py                 ← Plan / Subtask / Verify / ExecutionResult / LocatorDecision
│
├── planner/
│   ├── __init__.py
│   ├── planner.py             ← 调 LLM 把 user_prompt → Plan
│   └── prompts/
│       └── planner_system.md  ← 拆解规则 + few-shot
│
├── executor/
│   ├── __init__.py
│   ├── perceiver.py           ← 复用 labE00.capture：dom + screenshot + SoM
│   ├── som_runner.py          ← 把 SoM 截图注入 browser-use Agent
│   ├── verifier.py            ← 跑 VerifySpec 的断言
│   └── prompts/
│       └── som_system.md      ← 给 Agent 的 SoM 用法说明
│
├── codegen/
│   ├── __init__.py
│   ├── locator_resolver.py    ← AgentHistory + selector_map → LocatorDecision[]
│   ├── action_translator.py   ← browser-use action → Playwright 调用
│   └── flow_writer.py         ← 拼装 steps/NN_xxx.py + main.py
│
├── memory/
│   ├── __init__.py
│   └── store.py               ← flow 进度落盘 (state.json) 与读回
│
├── prompts/                   ← 共享 prompt 资源（占位）
│
└── artifacts/                 ← 运行产物
    └── <flow_id>/             ← 例如 20260427_153012_login_flow
        ├── plan.json
        ├── state.json         ← 当前进度
        ├── subtasks/
        │   └── T01/
        │       ├── history.json     ← browser-use AgentHistoryList 序列化
        │       ├── steps/           ← 每步快照（screenshot, screenshot_som, dom, selector_map）
        │       └── verify.json
        └── flows/
            ├── steps/
            │   ├── 01_open_login.py
            │   ├── 02_fill_credentials.py
            │   └── ...
            └── main.py        ← 串起所有 step 的入口
```

---

## 4. 关键流程详解

### 4.1 Planner：NL → Plan
- 输入：user_prompt + 站点根 URL（CLI 参数 / .env）
- 输出：[`Plan`](schemas.py)
- 规则（写进 [`planner_system.md`](planner/prompts/planner_system.md)）：
  - 每个 subtask **可独立验收**（有 verify 条件）
  - 每个 subtask 控制在**单页面阶段或一次跳转**内
  - verify 优先用 `url_contains` + `visible_texts`，避免依赖具体 selector
  - 子任务**线性依赖**，T(N+1) 的 precondition = T(N) 的 verify

### 4.2 Executor：subtask → ExecutionResult
对每个 subtask：
1. **Perceive**：
   - 复用 [`labE00/capture.py`](../autoResearch/labE00/capture.py)：拿 dom_state、selector_map、screenshot、CDP 真值 DPR。
   - 复用 [`labE00/visualize_som.py`](../autoResearch/labE00/visualize_som.py)：生成 `screenshot_som.png`。
2. **Decide**：调用 browser-use Agent 一步：
   - **关键改造**：browser-use 默认在截图前 `remove_highlights()`（见 [`screenshot_watchdog.py`](../../browser-use/browser_use/browser/watchdogs/screenshot_watchdog.py:60)），LLM 实际看到的是纯净图。
   - 我们在 [`som_runner.py`](executor/som_runner.py) 里通过 hook 替换：在 `BrowserStateSummary.screenshot` 被消费前，把它替换成 `screenshot_som.png` 的 base64。
   - **不改 browser-use 源码**，走 monkey-patch / wrapper 形式（v0.1）；如稳定再考虑提 PR。
3. **Verify**：
   - `url_contains`：当前 url 包含
   - `visible_texts`：CDP `Runtime.evaluate(document.body.innerText.includes(...))`
   - `element_present`：在新一帧 selector_map 里语义反查（复用 [`locator.py`](../autoResearch/labE00/locator.py) 思路）
   - `custom_js`：CDP 跑 JS，要求返回 bool
4. **Retry**：失败时 ≤ `subtask.retries` 次重跑 Perceive→Decide→Verify。
5. **Abort**：超过 retries → 标记 failed，停止后续 subtask，写 `state.json`，让用户决定。

### 4.3 Codegen：ExecutionResult → Playwright Step
对每个 passed subtask：
1. 解析 history.json 中的 action 序列，过滤掉 LLM 走错回头的步（按 verify 通过点截尾）。
2. 对每个 click/type 动作：
   - 取动作对应的元素索引 → 查当时的 selector_map
   - 调 [`locator_resolver.py`](codegen/locator_resolver.py) 决议出 Playwright locator（5 级优先级）。
3. 调 [`action_translator.py`](codegen/action_translator.py) 把 browser-use action 翻成 Playwright API 调用：
   - `click_element_by_index` → `await locator.click()`
   - `input_text` → `await locator.fill(value)`
   - `scroll` → `await page.mouse.wheel(...)` 或 `locator.scroll_into_view_if_needed()`
   - `wait` → `await page.wait_for_load_state(...)` / `await asyncio.sleep(...)`
4. 生成 `steps/NN_<slug>.py`：
   - 暴露 `async def run(page: Page) -> None` 函数
   - 顶部注释列原始 subtask.goal、verify 条件、生成时间
   - 每条动作上方注释当时的元素语义（来自 AX name / 可见文本）
5. 在 verify 末尾插入断言（把 VerifySpec 也翻译成 `expect(...).to_have_url(...)`）。

### 4.4 Flow 拼装：所有 step → main.py
- 模板：
  ```python
  async def main():
      async with async_playwright() as p:
          browser = await p.chromium.launch(headless=False)
          ctx = await browser.new_context(storage_state="auth.json")
          page = await ctx.new_page()
          from steps import (
              step_01_open_login,
              step_02_fill_credentials,
              ...
          )
          await step_01_open_login.run(page)
          await step_02_fill_credentials.run(page)
          ...
  ```
- 复用 [`browser_data/user_data`](../../browser_data/user_data) 已登录态作为 `storage_state`（如果 subtask 本身就是登录，则 main 里跑完登录后导出 `auth.json`）。

### 4.5 Memory：断点续跑
- `state.json` 记录每个 subtask 的 status + 当前页面 url。
- 下次启动 `run.py --resume <flow_id>`：跳过 passed 的 subtask，直接从首个 pending 开始（先 navigate 到上一个 verify 通过时的 url）。

---

## 5. SoM 集成策略（v0.1 最小可行）

```
browser-use 默认链路:
  Agent.step() → get_browser_state_summary(include_screenshot=True)
                → screenshot_watchdog.take_screenshot()
                  └─ 截图前调用 remove_highlights() 清除原生高亮
                → state.screenshot 是纯净图
                → 喂给 LLM

我们的注入点（不改源码）:
  在 Executor 里:
    1. 先调 perceiver.capture() 拿 selector_map + 干净截图
    2. 调 visualize_som.draw_som() 生成 screenshot_som.png
    3. monkey-patch: BrowserStateSummary.screenshot 属性的 getter 重定向到 SoM 图
       或：包一层 LLMMessageBuilder，在它把 screenshot 注入消息时替换成 SoM 图
    4. 在 system prompt 里加一段:
       "图中带数字编号的彩色框是页面元素索引，
        与 [index]<tag> 中的索引完全一致；
        直接用编号决定动作目标。"
```

> 风险：v0.1 用 monkey-patch 实现，写 1-2 个 hook 测试守住行为；若 browser-use 升级破坏，回退到「自起 Agent loop，不依赖 browser-use 的 prompt builder」。
> 风险点会在 [`som_runner.py`](executor/som_runner.py) 顶部写大注释。

---

## 6. 失败 / 兜底

| 场景 | 处理 |
|---|---|
| Planner 拆得太粗 | verifier 失败时把当前 subtask 拆成 2 个，重排 plan（v0.2） |
| LLM 反复点错 | 超 retries → status=failed，写 reason + 现场截图，停整个 flow |
| 元素 selector 不稳 | locator_resolver 标 `low confidence`，main.py 跑前 dry-run，失败再人工补 selector |
| 验证码 / 反爬 | 复用 [`ocr/`](../../ocr) 子模块（v0.1 走 cookie 注入，跳过登录环节） |
| browser-use 升级断 SoM | hook 测试报警 → 降级到「不喂 SoM 图，仅用文本 [index]」 |

---

## 7. 验收：v0.1 最小可跑通

**目标场景**：`登录言犀 → 进入工作台首页`（两个 subtask）

里程碑：
- M1：planner 能把上面这句拆成 2 个 subtask（verify 完整），输出可读 plan.json
- M2：T01 用 SoM 走完登录，verify 通过；history 落盘；现场截图含 SoM 编号
- M3：T01 codegen 出 `01_login.py`，独立 `python -m steps.01_login` 能跑通
- M4：T02 同上
- M5：`main.py` 串起 T01+T02，clean profile 下一键跑通

里程碑全过 → designAgent v0.1 ✅。

---

## 8. 与已有代码的关系

| 已有 | 在新框架的角色 |
|---|---|
| [`labE00/capture.py`](../autoResearch/labE00/capture.py) | Perceiver 直接调用 |
| [`labE00/visualize_som.py`](../autoResearch/labE00/visualize_som.py) | SoM 图生成器，原样复用 |
| [`labE00/schemas.py`](../autoResearch/labE00/schemas.py) | 不复用，designAgent 有自己的 schemas（粒度不同） |
| [`labE00/locator.py`](../autoResearch/labE00/locator.py) | locator_resolver 借鉴语义反查思路，不直接 import |
| [`autoResearch/explore.py`](../autoResearch/explore.py) | 仅做研究，不进 designAgent 主链路 |
| [`loginWithPrompt/`](../loginWithPrompt) | 反例参考——designAgent 必须**避免**那种硬编码超长 prompt |
| [`browser-use/`](../../browser-use) | 黑盒依赖，仅通过公开 API + 一处 monkey-patch |

---

## 9. 后续路线（占位）

- v0.2：Plan 自适应——subtask 失败时自动二次拆解
- v0.3：codegen 输出**带 self-heal 的 locator**（多 fallback + AX 校验）
- v0.4：runtime cache——同站点同动作的 locator 决议复用，跳过 LLM
- v0.5：抽象到 DSL（YAML），脱离 Playwright 绑定