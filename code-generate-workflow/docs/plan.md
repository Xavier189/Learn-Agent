# 实验排期与固化门槛

> Status: v0.1 · Aligned with DESIGN.md v0.2 · Last Updated: 2026-04-24
>
> 本文档是 DESIGN.md 的**执行层**。DESIGN.md 讲"为什么"，本文档讲"怎么排、怎么验收、什么条件允许进入下一步"。

---

## 0. 总体原则

- **E00 是硬门槛**：技术可行性不过，ADR-010 视觉+DOM 双通道就要重新设计
- **每个实验独立可跑**：不依赖下一个实验的完成
- **固化门槛不达标就停在 experiments/**，不污染 core/
- **每个实验结束必须产出一份 `findings/FXXX-*.md`**，讲清楚：做了什么、结论、固化了什么、下一步

---

## 1. 固化门槛（experiments → core）

代码从 `experiments/` 提升到 `core/` 必须同时满足：

| 门槛 | 说明 | 校验方式 |
|---|---|---|
| G-A 真实 fixtures | 至少 3 个真实页面/样本通过 | 对应 `fixtures/` 下文件可回归 |
| G-B zod 契约 | 输入输出都有 zod schema | 代码中存在 `.parse()` 或 `.safeParse()` |
| G-C 决策记录 | `findings/` 下有对应文档 | 人工审阅 |
| G-D 降级路径 | 失败有明确 fallback 或抛错处理 | 代码 review |

违反任何一条 → 留在 experiments/，不进 core/。

---

## 2. E00 · 视觉-DOM 反查可行性验证（硬门槛）

### 目标
验证 ADR-010 的技术可行性——能否做到"截图识别控件 + 反查 DOM"闭环。

### 产出
- `experiments/e00-visual-dom/run.ts`
- `fixtures/e00/jd-login.png` + `fixtures/e00/jd-login-mapping.json`
- `findings/F000-visual-dom-feasibility.md`

### 具体步骤
1. 用 Stagehand/Playwright 打开 JD 登录页
2. `page.screenshot()` 全页截图
3. 调 VL 模型：输入截图 + prompt "标出所有可交互控件的语义标签和边框坐标"
4. 对每个视觉控件，`page.evaluate((x, y) => document.elementFromPoint(x, y), cx, cy)` 拿到 DOM handle
5. 通过 handle 提取 `{tagName, role, ariaLabel, classes, outerHTML摘要}`
6. 产出 `visualDomMap`：视觉语义 + DOM 元信息 对齐表
7. 手工抽查 3 个关键控件（用户名框 / 密码框 / 登录按钮）是否对齐正确

### 验收标准（任一不过就算失败）
- [ ] 3 个关键控件视觉-DOM 对齐正确率 100%
- [ ] VL 模型能给出合理语义标签（不是乱码）
- [ ] `elementFromPoint` 能拿到可交互的叶子节点（不是大容器 div）
- [ ] 整条链路端到端耗时 ≤ 15 秒

### 失败应对
- 如果 VL 模型识别差 → 换模型 or 改 prompt，仍不行则 ADR-010 降级为 V2 方案
- 如果反查拿到错误节点 → 尝试 `getNodeForLocation` (CDP)，仍不行则评估替代方案

### 固化决策
- E00 通过 → 进入 E01，把可复用部分挪到 `core/visual_dom.ts`
- E00 失败 → 回头改 DESIGN.md，可能退回 v0.1 的 a11y 主路径

---

## 3. E01 · Perceiver 页面指纹（视觉+DOM 双通道）

### 前置
E00 通过

### 产出
- `core/perceiver.ts`
- `fixtures/fingerprints/{login,workbench,call_page}.json`
- `findings/F001-perceiver.md`

### 验收
- [ ] 指纹 schema 有 zod 约束（G-B）
- [ ] JD 登录页 / 工作台 / 通话页 各抓一份 fixture（G-A）
- [ ] 同一页面两次抓取 `a11yHash` 一致
- [ ] `visualDomMap` 能标记 `conflict=true`（以 `aria-label=phone` 为典型案例）

---

## 4. E02 · Classifier 状态识别 + expectedOutcome

### 前置
E01 的 fixtures 可用

### 产出
- `core/classifier.ts` + 系统 prompt
- `findings/F002-classifier.md`

### 验收
- [ ] 对 E01 的 3+ fixtures 分类准确率 ≥ 90%
- [ ] 生成的 `expectedOutcome` 可被 Verifier 消费（至少一个可验证字段）
- [ ] 单次 LLM 调用上下文 ≤ 4k token（ADR-008）
- [ ] 失败兜底：低置信度时返回 `unknown` 而非强行猜测

### 离线测试重点
不再起浏览器，用 fixtures 跑整个测试集，便于快速迭代 prompt。

---

## 5. E03 · UI Pattern 库 + Verifier

### 前置
E01 + E02 通过

### 产出
- `core/patterns/button_click.ts`
- `core/patterns/form_fill.ts`
- `core/patterns/table_row_click.ts`
- `core/verifier.ts`（假设-验证闭环 · ADR-012）
- `findings/F003-patterns.md`

### 验收
- [ ] 每个 Pattern 在 2+ 真实页面上成功
- [ ] `aria-label=phone` 模拟陷阱场景：Pattern 能自动回滚并选下一候选
- [ ] Verifier 支持 4 种 `expectedOutcome` 信号（URL / 新元素 / 消失元素 / 文本）
- [ ] 危险动作（黑名单）强制 DryRun，不跑假设-验证循环

---

## 6. E04 · Orchestrator + Login Capability

### 前置
E01+E02+E03 都进了 core/

### 产出
- `core/orchestrator.ts`
- `core/login.ts`（复用 src/ 现有 captcha 逻辑）
- `recipes/login-to-workbench.json`（首份真实 Recipe）
- `runs/<ts>/` 完整 trace
- `findings/F004-orchestrator.md`

### 验收
- [ ] 业务描述**仅为自然语言**，不含 selector/XPath/DOM 指引（ADR-011）
- [ ] agent 自主跑通 登录 → 工作台 两步
- [ ] Recipe 每步含 `evidenceChain` 证据链
- [ ] 主循环有步数上限 + 状态回退检测 + 卡住检测

---

## 7. E05 · Recipe 回放器

### 前置
E04 产出可用 Recipe

### 产出
- `core/runner.ts`
- `findings/F005-runner.md`

### 验收
- [ ] 用 E04 的 Recipe 无 LLM 回放成功
- [ ] locator 失败时走自愈（stagehand.act）并回写 Recipe
- [ ] 连续 10 次回放稳定性验证
- [ ] L2 模式下单次回放 LLM 调用 ≤ 3 次（G3）

---

## 8. E06 · 完整外呼小循环

### 前置
所有前序实验通过

### 产出
- `recipes/jd-outbound.json`
- `findings/F006-full-loop.md`

### 验收
- [ ] 端到端跑通 1 圈：登录→选任务→拨号→话后→回列表
- [ ] 禁止 prompt 里出现任何 CSS/XPath（ADR-011 红线）
- [ ] 对照 `fixtures/reference-prompt-jd.md`，每个 browser-use 踩过的坑本方案都能自愈或显式处理
- [ ] 连续循环 10 轮无人干预

---

## 9. 进度追踪

- 当前阶段：**准备 E00**
- 预期节奏：E00（1 天）→ E01-E03 各 1-2 天 → E04 2-3 天 → E05-E06 各 1-2 天
- 总预期：2-3 周完成 V1

任何实验延期或阻塞，在对应 findings/ 文档顶部标记并更新本文件。