# 实验排期与固化门槛（browser-use 版）

> Status: v0.1 · Aligned with plan.md (Stagehand 版) · Last Updated: 2026-04-24
>
> 本文档是把 [`plan.md`](docs/plan.md) 适配到 **browser-use (Python) + Qwen/DashScope** 技术栈的执行计划。
> Stagehand 版讲"TS + 视觉-DOM 双通道 + Pattern 库"；本文档讲"Python + 简化DOM+AX双通道 + 回调 Hook + Recipe"。
>
> 代码落点基线：
> - 实验沙盒：[`src/autoResearch/experiments/`](src/autoResearch/experiments/)
> - 已固化库：[`src/autoResearch/core/`](src/autoResearch/core/)
> - 现有 Demo 参考：[`src/autoResearch/explore.py`](src/autoResearch/explore.py)
> - 登录基线：[`src/loginWithPrompt/login.py`](src/loginWithPrompt/login.py)

---

## 0. 总体原则

- **E00 是硬门槛**：browser-use 的"简化 DOM + 截图"双通道能不能稳定反查出目标元素，不过就退回"只用简化 DOM"的 V2 方案。
- **每个实验独立可跑**：不依赖下一个实验的完成，都能通过 `python -m autoResearch.experiments.eXX.run` 跑。
- **固化门槛不达标就停在 `experiments/`**，不污染 `core/`。
- **每个实验结束必须产出 `findings/FXXX-*.md`**：做了什么、结论、固化了什么、下一步。
- **不改 browser-use 源码**，只通过官方暴露的 4 大扩展点：
  1. `Agent(register_new_step_callback=...)` —— 每步 LLM 出决策后
  2. `Agent(register_done_callback=...)` —— 跑完
  3. `agent.run(on_step_start=..., on_step_end=...)` —— 通用 hook
  4. `AgentHistoryList.save_to_file` / `model_actions()` / `screenshot_paths()` —— 产物查询

---

## 1. 固化门槛（experiments → core）

代码从 `experiments/` 提升到 `core/` 必须同时满足：

| 门槛 | 说明 | 校验方式 |
|---|---|---|
| G-A 真实 fixtures | 至少 3 个真实页面/产物通过回归 | `fixtures/` 下 JSON/截图可回放 |
| G-B Pydantic 契约 | 输入输出都有 Pydantic `BaseModel` | 代码中存在 `.model_validate()` |
| G-C 决策记录 | `findings/` 下有对应文档 | 人工审阅 |
| G-D 降级路径 | 失败有明确 fallback 或抛错处理 | 代码 review |
| G-E 异步一致 | 所有对 browser-use 的调用都是 `async` | 无同步阻塞 I/O |

违反任何一条 → 留在 `experiments/`，不进 `core/`。

---

## 2. E00 · 简化DOM + 截图 双通道可行性验证（硬门槛）

### 目标
验证 browser-use 默认输出是否够用来做"感知 → 决策 → 验证"闭环。重点回答：
- 简化 DOM（`dom_state.llm_representation()`）对 JD 平台的**覆盖率**？
- `selector_map[i]` 的 `xpath` 在下一步是否**还能定位到同一元素**（稳定性）？
- 截图 + 简化 DOM 组合，能不能让 LLM**不依赖 `[index]`** 也能定位目标？

### 产出
- `src/autoResearch/experiments/e00_dual_channel/run.py`
- `fixtures/e00/jd-login/{llm_dom.txt, selector_map.json, screenshot.png}`
- `fixtures/e00/jd-workbench/...`
- `findings/F000-dual-channel-feasibility.md`

### 具体步骤
1. 复用 [`explore.py`](src/autoResearch/explore.py) 的回调机制，但**只跑到登录页和工作台两个状态**就中断。
2. 在 `on_new_step` 里同时落盘：
   - `llm_representation()` 文本（LLM 视角）
   - `selector_map` 每个 index 的 `xpath` / `attributes` / `ax_name` / `bbox`
   - 截图（`browser_session.take_screenshot()` 或 history 自带）
   - **额外**：`browser_session.cdp_client.send.DOM.getOuterHTML()` 拿一份原始 HTML 做对照
3. 写一个**反查器** `locate_by_semantics(semantic_label) -> DOMElement`：
   - 输入"用户名输入框"这种自然语言
   - 从 `selector_map` 里找 `ax_name` / `placeholder` / `aria-label` 最匹配的
   - 输出 xpath + 置信度
4. 手工抽查 3 个关键控件（用户名框 / 密码框 / 登录按钮）是否命中正确。
5. 复跑一次，检查 xpath 在两次抓取间是否稳定。

### 验收标准（任一不过就算失败）
- [ ] 3 个关键控件"语义 → DOM"命中正确率 100%
- [ ] 简化 DOM 覆盖率：页面上肉眼可见的主要交互控件 ≥ 90% 出现在 `selector_map`
- [ ] 两次抓取同一页，相同控件的 `xpath` 一致率 ≥ 95%
- [ ] 单步端到端（抓 + 序列化 + 落盘）耗时 ≤ 5 秒
- [ ] 登录页验证码图片的 `src` 能从 DOM 里拿到（验证图片回传链路可行）

### 失败应对
- 简化 DOM 覆盖率低 → 关掉 `paint_order_filtering` 和 `viewport_threshold`（在 `BrowserProfile` 里）看看是不是被过滤了
- xpath 不稳定 → 改用 `DOMInteractedElement.stable_hash` 作 key（browser-use 内置）
- LLM 看不懂简化 DOM → 启用 `use_vision=True`，让截图兜底

### 固化决策
- E00 通过 → 进入 E01，把 `locate_by_semantics` 挪到 [`core/perceiver.py`](src/autoResearch/core/perceiver.py)
- E00 失败 → 回头评估是否需要切到 stagehand/playwright 自己控浏览器

---

## 3. E01 · Perceiver 页面指纹（简化DOM + AX + 截图 三通道）

### 前置
E00 通过

### 产出
- `src/autoResearch/core/perceiver.py`
- `fixtures/fingerprints/{login,captcha,workbench,call_page}.json`
- `findings/F001-perceiver.md`

### 关键设计
指纹 schema（Pydantic）：
```python
class PageFingerprint(BaseModel):
    url: str
    title: str
    a11y_hash: str              # ax_tree roles+names 哈希
    dom_hash: str               # 简化 DOM 哈希
    interactive_count: int      # selector_map 大小
    key_regions: list[Region]   # 顶栏/侧栏/主区域 的 bbox + 主要语义
    dom_map: dict[str, Element] # semantic_label -> xpath + stable_hash
    screenshot_path: str
```

### 验收
- [ ] 指纹 schema 有 Pydantic 约束（G-B）
- [ ] JD 登录页 / 验证码页 / 工作台 / 通话页 各一份 fixture（G-A）
- [ ] 同一页面两次抓取 `a11y_hash` 一致率 ≥ 95%
- [ ] `dom_map` 能标记 `conflict=true`（当多个控件命中同一语义标签时，例如多个"phone"）
- [ ] Perceiver 本身**不调 LLM**，全部靠 browser-use 原生输出 + 规则匹配

---

## 4. E02 · Classifier 状态识别 + expectedOutcome

### 前置
E01 的 fixtures 可用

### 产出
- `src/autoResearch/core/classifier.py` + 系统 prompt（Qwen 适配）
- `findings/F002-classifier.md`

### 关键设计
- 输入：`PageFingerprint`（不是原始 DOM，省 token）
- 输出：
  ```python
  class PageState(BaseModel):
      state_label: Literal["login", "captcha", "workbench", "call_page", "unknown"]
      confidence: float
      expected_outcome: ExpectedOutcome  # Verifier 要消费的
  class ExpectedOutcome(BaseModel):
      url_contains: str | None
      text_appears: list[str] = []
      element_appears: list[str] = []   # semantic_label
      element_disappears: list[str] = []
  ```

### 验收
- [ ] 对 E01 的 4+ fixtures 分类准确率 ≥ 90%
- [ ] 生成的 `expected_outcome` 可被 Verifier 消费（至少一个可验证字段）
- [ ] **单次 LLM 调用上下文 ≤ 4k token**（指纹化的意义就在这）
- [ ] 失败兜底：`confidence < 0.6` 时返回 `unknown` 而非强行猜测
- [ ] **离线测试**：不启动浏览器，只用 fixtures 跑整个测试集，方便快速迭代 prompt

---

## 5. E03 · UI Pattern 库 + Verifier

### 前置
E01 + E02 通过

### 产出
- `src/autoResearch/core/patterns/button_click.py`
- `src/autoResearch/core/patterns/form_fill.py`
- `src/autoResearch/core/patterns/captcha_solve.py`  ← 复用 [`ocr/captcha_ocr.py`](ocr/captcha_ocr.py)
- `src/autoResearch/core/patterns/table_row_click.py`
- `src/autoResearch/core/verifier.py`（假设-验证闭环）
- `findings/F003-patterns.md`

### 关键设计
Pattern 是**小的、可组合、可验证**的动作封装，底层调 browser-use 的低层 action（`click_element_by_index` / `input_text` / `go_to_url`）：
```python
class ButtonClickPattern:
    async def execute(self, agent, semantic_label, expected: ExpectedOutcome):
        candidates = perceiver.find_by_semantics(semantic_label)
        for cand in candidates:
            snapshot_before = await perceiver.snapshot()
            await agent.act({"click_element_by_index": {"index": cand.index}})
            if await verifier.check(expected, snapshot_before):
                return Success(cand)
        return Failure("all candidates exhausted")
```

### 验收
- [ ] 每个 Pattern 在 2+ 真实页面上成功
- [ ] `aria-label=phone` 歧义陷阱：多候选时 Pattern 能自动回滚并选下一个
- [ ] Verifier 支持 4 种 `expected_outcome` 信号（URL / 新元素出现 / 元素消失 / 文本出现）
- [ ] 危险动作（登出 / 删除 / 提交支付）强制 DryRun，不跑假设-验证循环
- [ ] Pattern 失败时记录 `evidence_chain`（前后指纹 + 截图路径），供后续复盘

---

## 6. E04 · Orchestrator + Login Capability

### 前置
E01+E02+E03 都进了 `core/`

### 产出
- `src/autoResearch/core/orchestrator.py`
- `src/autoResearch/core/capabilities/login.py`（复用 [`src/loginWithPrompt/login.py`](src/loginWithPrompt/login.py) 的 prompt 工程 + [`ocr/`](ocr/) 的验证码逻辑）
- `recipes/login-to-workbench.json`（首份真实 Recipe）
- `runs/<ts>/` 完整 trace（复用 `explore.py` 的 `artifacts/` 结构）
- `findings/F004-orchestrator.md`

### 关键设计
- Orchestrator 是**外层 Agent**，不直接调 LLM 跑整个任务，而是：
  1. Perceiver 抓指纹
  2. Classifier 判当前状态
  3. 查 Capability 注册表：当前状态 + 最终目标 → 选哪个 Pattern
  4. 执行 Pattern，Verifier 校验
  5. 循环直到达成 / 超步数 / 卡死
- browser-use 的 `Agent` 作为**底层执行器**而非决策者，在"没有 Pattern 匹配时"才回退到让它自由探索。

### 验收
- [ ] 业务描述**仅为自然语言**，不含 selector/XPath/DOM 指引
- [ ] Orchestrator 自主跑通 登录 → 工作台 两步
- [ ] Recipe 每步含 `evidence_chain` 证据链
- [ ] 主循环有步数上限（默认 30）+ 状态回退检测（连续 2 步指纹不变即报警）+ 卡住检测
- [ ] 验证码自动识别 → 失败刷新 → 再识别，最多 3 次
- [ ] Recipe 文件只含：自然语言目标 + 状态路径 + 每步选中的 Pattern + 证据

---

## 7. E05 · Recipe 回放器

### 前置
E04 产出可用 Recipe

### 产出
- `src/autoResearch/core/runner.py`
- `findings/F005-runner.md`

### 关键设计
三档回放：
- **L1（纯录制）**：严格按 Recipe 的 xpath 走，不调 LLM
- **L2（自愈）**：xpath 失败 → 回退到 Pattern（用 semantic_label 重新定位）→ 仍失败 → 回退到 Perceiver+Classifier 重规划
- **L3（纯 LLM）**：彻底退化为直接跑 `explore.py` 模式

### 验收
- [ ] L1 用 E04 的 Recipe 无 LLM 回放成功
- [ ] L2 locator 失败时走自愈，并把新 xpath 回写 Recipe
- [ ] 连续 10 次回放稳定性验证（至少 8 次完整成功）
- [ ] L2 模式下单次回放 LLM 调用 ≤ 3 次

---

## 8. E06 · 完整外呼小循环

### 前置
所有前序实验通过

### 产出
- `recipes/jd-outbound.json`
- `findings/F006-full-loop.md`

### 验收
- [ ] 端到端跑通 1 圈：登录 → 选任务 → 拨号 → 话后 → 回列表
- [ ] 禁止 prompt 里出现任何 CSS/XPath/DOM 指引（红线）
- [ ] 对照 [`src/loginWithPrompt/login.py`](src/loginWithPrompt/login.py) 踩过的坑（验证码识别失败 / SPA 加载卡住 / 反爬），本方案都能自愈或显式处理
- [ ] 连续循环 10 轮无人干预
- [ ] 产物目录结构同 [`src/autoResearch/artifacts/20260424_100225/`](src/autoResearch/artifacts/)，可直接喂给后续训练

---

## 9. 与 Stagehand 版 plan.md 的映射关系

| Stagehand 版 | browser-use 版 | 差异说明 |
|---|---|---|
| 视觉 VL 模型 + `elementFromPoint` 反查 | 简化 DOM + AX + 截图 三通道 | browser-use 已内置 AX 树合并，不用自己做视觉识别 |
| zod schema | Pydantic BaseModel | Python 等价物 |
| `stagehand.act` | `Agent.multi_act` / `click_element_by_index` | 底层动作执行器 |
| `getNodeForLocation` (CDP) | `selector_map[i]` 直接给 xpath | 不需要坐标反查 |
| a11yHash | `a11y_hash` | 同名 |
| visualDomMap | `dom_map: semantic_label -> Element` | 去掉"视觉"前缀，改由 AX 驱动 |
| `recipes/*.json` (TS types) | `recipes/*.json` (Pydantic dump) | 格式兼容 |
| ADR-010 视觉-DOM 双通道 | 简化DOM + AX + 截图 三通道 | 更符合 browser-use 架构 |
| ADR-011 自然语言红线 | 同左 | 直接继承 |
| ADR-012 假设-验证闭环 | Verifier + expected_outcome | 同左 |

---

## 10. 关键风险与技术债

### 已知风险
1. **SPA 反爬**：当前 `explore.py` 跑 JD 工作台时，登录成功但 `/6/app` 页面 DOM 长期只有"加载中…"。判断是 Playwright 受控浏览器被检测。
   - **E00 阶段必须先解决**，否则后续全部实验跑不起来
   - 方案 A：`BrowserSession(cdp_url="http://localhost:9222")` 连外部 Chrome
   - 方案 B：`user_data_dir=browser_data/` 持久化登录态跳过登录环节
2. **Qwen 结构化输出**：DashScope 对 JSON Schema 支持弱，`dont_force_structured_output=True` 已在用，但偶发 LLM 输出非法 JSON。需要 Orchestrator 层重试。
3. **selector_map index 不跨步**：`[3]` 在下一步可能指向完全不同的元素，Pattern 必须用 `stable_hash` 或 xpath 重定位。

### 技术债
- `explore.py` 里 `on_new_step` 是**同步 await 写 JSON**，单步耗时可能拖到 step_timeout(180s)。E01 固化时要改成 `asyncio.create_task(write_json(...))` 后台落盘。
- `browser-use` 的 `AgentHistoryList.save_to_file` 实测 300KB+，E05 回放时不要整体加载，改流式读。

---

## 11. 进度追踪

- 当前阶段：**准备 E00**（`explore.py` 已跑通一次，但工作台没进去，反爬问题待解）
- 预期节奏：E00（2 天，含反爬攻关）→ E01-E03 各 1-2 天 → E04 2-3 天 → E05-E06 各 1-2 天
- 总预期：**2-3 周完成 V1**

任何实验延期或阻塞，在对应 `findings/` 文档顶部标记并更新本文件。