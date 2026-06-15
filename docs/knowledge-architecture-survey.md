# 知识沉淀架构调研：从 JSON Manifest 到 Skill 生态

> 状态：技术调研报告（2026-05-26）
> 受众：Page Agent 项目维护者、产品决策者
> 目的：评估「Agent 自主探索 → 业务知识沉淀 → 后续任务复用」这条主链的当前实现是否还能继续演进，以及业界更专业的方案是什么。
>
> 本文不写代码、不立刻执行任何变更。落地路径见姊妹文档 [knowledge-architecture-migration-plan.md](./knowledge-architecture-migration-plan.md)。

---

## 1. 问题陈述

当前我们的「学习产物」是一份 JSON `ToolSetManifest`：站点元信息 + 一组 `atoms`（带 locator 的原子动作）+ 一组 `macros`（atom 序列）。

这份 schema 在 [packages/toolset/src/manifest.ts](../packages/toolset/src/manifest.ts) 用 Zod 定义；由 [packages/explorer/src/recorder.ts](../packages/explorer/src/recorder.ts) 录制；由 [packages/toolset/src/compile.ts](../packages/toolset/src/compile.ts) 编译为可执行 tool 列表；由 [packages/toolset/src/Executor.ts](../packages/toolset/src/Executor.ts) 注入到 `MultiPageAgent`。

它在 demo 里跑得通，但作为长期承载「全面业务知识」的载体，至少有 **七个根本性局限**：

| # | 局限 | 后果 |
|---|---|---|
| 1 | **无业务语义**：atom 只记 locator + action + elementText，不记「这个按钮代表什么业务对象、隶属哪种业务实体、操作前提是什么」 | LLM 看到 `click_dial_button` 不知道它属于「客户外呼场景」，无法在新任务里自主组合 |
| 2 | **macro = 固定序列**，没有控制流（条件、循环、异常分支） | 真实业务流程「找到客户 → 如果是 VIP 走 A 否则走 B → 失败重试 3 次」表达不了 |
| 3 | **参数化贫弱**：macro `params` 是 JSON Schema，但 step 里只能用 `$param` 字面替换，没有计算、转换、调用其他 macro 返回值 | 复杂表单填充必须手写 N 个相似 macro |
| 4 | **locator 脆弱**：xpath/css/anchor 三种 fallback 是静态的，页面一改全废 | 客户每次升级 CRM 就得重学 |
| 5 | **不可检索**：整份 manifest 一次性塞进 system prompt，几十个 macro 就开始抢上下文窗口 | 积累 100+ 业务工具就会 OOM |
| 6 | **无知识层级**：raw trace、episodic memory、procedural skill、declarative rule 全混在一份 JSON 里，没有分层 | 无法表达「这条经验来自一次成功执行（episode）vs 这条是公司硬性规则（rule）」 |
| 7 | **不可移植**：site 字段写死域名，A 公司的 CRM manifest 没法用在 B 公司，哪怕业务流程一致 | 跨客户复用 = 0 |

业界已有更成熟的范式。下面分四类整理。

---

## 2. 业界范式扫描

### 2.1 Claude Skills（Anthropic 官方）— 文件系统 + 渐进式披露

**核心思想**：Skill 是一个文件夹，根目录必有 `SKILL.md`（YAML frontmatter + Markdown 正文），可附带任意脚本、参考文档、模板。Agent 启动时只把 frontmatter 的 `name` + `description` 拉进 system prompt（约 100 token / skill），任务匹配时才读 SKILL.md 正文，正文里再用 `[reference/finance.md](reference/finance.md)` 形式按需引用更深的文件。

```
crm-outbound-call/
├── SKILL.md                # YAML frontmatter + 任务说明 + 工作流
├── workflows/
│   ├── dial-customer.md    # 详细步骤 + 异常处理
│   └── log-call-result.md
├── reference/
│   ├── customer-fields.md  # 业务字段说明
│   └── call-statuses.md
├── scripts/
│   └── validate-phone.py   # 可执行脚本（执行而非加载到上下文）
└── examples/
    └── successful-call.json
```

**关键技术决策**：
- 名称必须 `[a-z0-9-]{1,64}`，描述 ≤ 1024 字符且第三人称（"Processes Excel files…" 而不是 "I can…"）。
- SKILL.md 正文 ≤ 500 行，超出就拆文件——这是渐进披露的核心约束。
- 引用层级 ≤ 1 级（SKILL.md → reference.md，不要再 reference.md → details.md），因为 Claude 在多级链中可能只读前 100 行就停。
- 长 reference 文件开头放 ToC，让 LLM 在 partial-read 模式下也能感知全貌。

**为什么这套适合我们**：
1. 每个 macro/atom 升级成一个 Skill 文件夹后，**业务说明 + 工作流 + 参考资料 + 可执行脚本**全在一起，自然分层。
2. 100+ 个 Skills 也只占 ~10K token system prompt（只是 metadata），实际任务只展开命中的那个。
3. **客户上传 Skill = 拖一个文件夹**，比让客户编辑 JSON 友好十倍。
4. Anthropic 已经把这套体系跑在生产上，工具链（`@anthropic-ai/claude-code`、Claude Code、Claude API Skills 上传）现成。

参考：[Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)、[Progressive Disclosure as a System Design Pattern](https://open.substack.com/pub/swirlai/p/agent-skills-progressive-disclosure)。

---

### 2.2 Voyager — Code as Skill + 向量检索（学术界标杆）

NVIDIA 2023 年的 [Voyager](https://voyager.minedojo.org/) 在 Minecraft 里跑通了「LLM 自主写代码 → 自验证 → 入库 → 后续按需检索」的完整闭环。架构有三大块：

1. **Automatic Curriculum**：GPT-4 决定下一步该学什么（探索性）。
2. **Iterative Prompting Mechanism**：把环境反馈（执行错误、自验证）喂回去让 LLM 修代码，平均 4 轮收敛。
3. **Skill Library**：核心创新——

> Each skill is a **JavaScript function** with a docstring describing what it does. Skills are stored by computing an **embedding of the docstring** using a sentence-transformer; at task time, top-K nearest skills are retrieved and pasted into the prompt. New skills are added only after self-verification (LLM judges whether the goal was achieved). Skills can call previously stored skills, enabling compositional growth.

**对比我们当前实现**：

| 维度 | Voyager | 我们的 Manifest |
|---|---|---|
| 知识载体 | 可执行 JS 代码（Mineflayer API） | 声明式 JSON |
| 表达力 | 图灵完备（条件、循环、调用其他 skill） | 固定序列 + 字面参数替换 |
| 检索 | docstring embedding + top-K | 全部塞进 system prompt |
| 准入 | 自验证通过才入库 | 录到就入 |
| 组合 | skill 调用 skill | macro 引用 macro（同样支持，但没有运行时数据流） |

**学术佐证**：[Agentic Skills — Beyond Tool Use in LLM Agents (2026)](https://arxiv.org/html/2602.20867)、[Programmatic Skill Induction with Neuro-Symbolic Learning (2026)](https://arxiv.org/html/2605.01293v1)、[Skill Learning for Autonomous Web Agents (2026)](https://arxiv.org/html/2604.13318v1) 都把「Code as Skill + 检索」作为长程 web 任务的事实标准。

**关键启发**：浏览器 agent 完全适用——`PageController` 暴露的 `clickByLocator/inputText/getDom` 就是我们的 "Mineflayer API"；TS 比 JSON 表达力强得多。

---

### 2.3 Agent Workflow Memory（CMU 2024，2026 ICML）— 工作流诱导

[AWM (arXiv:2409.07429)](https://arxiv.org/abs/2409.07429) 提出了一个我们当前完全没有的环节：**workflow induction**。

> 不要把每次执行的轨迹直接当 skill 入库。轨迹中真正可复用的部分需要从多次执行里**归纳**出来：哪些步骤是稳定模式（核心骨架），哪些是任务特定参数（应抽象成变量）。AWM 用 LLM 后处理一批 trace，归纳出参数化工作流。

**离线变体**：从历史 demo 集中预提取 workflows。**在线变体**：边执行边归纳，每完成一个任务就尝试与之前的 workflow 合并。

**对我们的启发**：
- 当前我们的「录一个 macro」≈ 单次轨迹直接入库。客户录三次「外呼客户」，得到三个略有差异的 macro，没有一个是干净的。
- 加一层「归纳器」（一个轻量 LLM call）把多个 trace 合并成一个参数化 skill，能极大提升复用率和稳定性。
- Mind2Web、WebArena 上 AWM 把成功率拉到 51.1%（离线）、35.5%（在线），相对基线 +24% 和 +51%——这是有数据支撑的。

参考：[Agent Workflow Memory (AWM) Overview](https://www.emergentmind.com/topics/agent-workflow-memory-awm)。

---

### 2.4 工业方案：Browser-use / Workflow Use / Skyvern — RPA 2.0 流派

业界三个主要工程实现，路线略有不同：

| 系统 | 知识载体 | 自愈策略 | 客户上传 |
|---|---|---|---|
| **[Browser-use Workflow Use](https://news.ycombinator.com/item?id=44007065)** | 录制为 deterministic JSON 步骤 + 自动 LLM fallback | 当确定性步骤失败，LLM 接管这一步并继续 | ✅ 推崇「录一次 → 永久回放」 |
| **[Skyvern](https://github.com/Skyvern-AI/skyvern)** | 视觉 + DOM 双通道决策，无固定 selector | 每次都让 LLM 看页面再决定，本质上不存 selector | ❌ 没有 "skill" 概念，每次都是新任务 |
| **[Axiom.ai (Chrome Ext)](https://www.skyvern.com/blog/browser-use-vs-axiom-which-browser-automation-tool-wins-in-december-2025/)** | 录制 → Puppeteer 脚本 | 几乎无（脆） | ✅ 但纯传统 RPA |

**Workflow Use 的「RPA 2.0」叙事**：录制阶段产出 deterministic 步骤（快、便宜、可审计），运行时遇到失败由 LLM 接管（鲁棒）。这对应我们 manifest 当前的 "assist mode" 概念，但他们做得更彻底——`workflow.json` 是完全 self-contained 的。

**对我们的启发**：
- 「客户能上传业务知识」这条产品诉求，工业界已经验证可行——但前提是格式要**比 JSON Schema 更友好**（Markdown + 可选脚本）。
- 自愈策略要想稳定，**locator 必须有视觉/语义兜底**，不能只靠 xpath/css/anchor 三层。

---

## 3. 知识分层模型（Memory–Skills–Rules Spectrum）

[Unifying Memory, Skills, and Rules in LLM Agents (2026)](https://arxiv.org/html/2604.15877) 提出一个非常清晰的四层模型，我直接借用：

| 层 | 名称 | 形态 | 例子（我们的 CRM 场景） | 我们当前位置 |
|---|---|---|---|---|
| L0 | **Raw Trace** | 完整执行轨迹（每个 click、每个 DOM dump） | "Session_2026-05-25-14-32 完整 history" | ✅ 已有（`history`） |
| L1 | **Episodic Memory** | 单次任务的精简成功路径 | "上次给张三外呼是这样走的" | ⚠️ 部分有（macro 算简化的 episode） |
| L2 | **Procedural Skill** | 从多个 episode 归纳出的可复用、参数化技能 | "外呼任意客户的标准流程，参数：customerId" | ❌ 缺失（macro 没有归纳过程） |
| L3 | **Declarative Rule** | 业务约束、不变量、硬性规则 | "VIP 客户必须由专员外呼"、"夜间禁止呼叫" | ❌ 完全没有 |

**目标架构**：让我们的「学习沉淀」体系能同时承载 L0–L3 四层，且层与层之间有清晰的提升通道（L0→L1 by 成功完成、L1→L2 by 归纳、L2→L3 by 显式声明 / 客户上传）。

---

## 4. 推荐方案：**Hybrid Skill = Markdown SKILL.md + 可选 TypeScript 代码 + 向量检索**

综合以上四派，我的推荐是**不偏向纯 Code as Skill 也不偏向纯 Markdown Skill，而是采用混合形态**：

### 4.1 核心结构

每个学到的业务能力是一个 **Skill 文件夹**：

```
skills/
└── crm.alibaba/                         # 命名空间（按站点/租户/业务域）
    └── outbound-call/
        ├── SKILL.md                     # ★ 必填。YAML frontmatter + 自然语言说明 + 步骤
        ├── steps/
        │   ├── locate-customer.md       # 子流程
        │   └── fill-call-form.md
        ├── atoms/
        │   ├── click-dial-button.json   # 仍然是 atom（locator + action）
        │   └── input-call-note.json
        ├── code/                        # 可选：TS 函数（Code as Skill）
        │   └── dial-with-retry.ts       # 复杂控制流走代码
        ├── rules/                       # 可选：声明式约束
        │   └── no-vip-after-hours.md
        └── examples/
            └── trace-2026-05-25.json    # 真实 trace 样本（评测用）
```

### 4.2 SKILL.md 的 frontmatter

```yaml
---
name: crm-outbound-call             # [a-z0-9-]{1,64}
description: >                       # ≤ 1024 字符，第三人称
  Initiates an outbound call to a customer in CRM, fills the call form,
  and logs the result. Use when the user says 拨打/外呼/打电话给某客户.
version: 0.3.1                       # semver
sites:                               # 适用站点（支持多个，pattern 形式跨系统迁移）
  - host: crm.alibaba.com
  - host: crm.alibaba-inc.com
business-domain: customer-service    # 业务域分类，用于跨站点检索
preconditions:
  - customer-detail-loaded
expects:
  - call-initiated
parameters:
  customerId: { type: string, required: true }
  callPurpose: { type: string, enum: [sales, support, survey] }
provenance:
  source: agent-explored             # agent-explored | human-uploaded | imported
  recordedAt: 2026-05-25T14:32:00Z
  inducedFrom: 3                     # 由几次 trace 归纳而成
  selfVerified: true
---

# Outbound Call Workflow

## When to use
[自然语言说明，LLM 选择技能时主要依赖这一段]

## Steps
1. Locate customer card → see [steps/locate-customer.md](steps/locate-customer.md)
2. Click dial → atom [`click-dial-button`](atoms/click-dial-button.json)
3. ...

## Rules
- VIP 客户外呼前必须加载工单——see [rules/no-vip-after-hours.md](rules/no-vip-after-hours.md)
```

### 4.3 编译执行模型

启动时：
```
SkillRegistry.scan(skillsDir)
  → 解析所有 SKILL.md 的 frontmatter
  → 计算 description 的 embedding（本地用 ONNX 跑 bge-small 或调云端）
  → 建立 site/domain 索引
```

任务到来：
```
agent.execute(task)
  ↓
[Skill 召回阶段]
  - 当前 URL → 按 site pattern 过滤候选 skill 集合
  - task description → 在候选集上做 top-K embedding 搜索 (K=3-5)
  - 召回的 skill metadata（仅 frontmatter）注入 system prompt
  ↓
[展开阶段] LLM 决定调用某个 skill
  - 加载该 skill 的 SKILL.md 正文 + 它显式引用的子文件
  - 暴露给 LLM：
    · 该 skill 的 atoms（编译为 click_xxx 原子工具）
    · 该 skill 的 code/*.ts（编译为命名工具，运行在 sandbox）
    · 关联 rules（注入为额外 system instruction）
  ↓
[执行阶段] 复用现有 PageAgentCore 机制
```

### 4.4 录制路径升级

录制流程从「直接产 manifest」改成「产 episode → 归纳为 skill」：

```
Explorer 录制
  → Recorder 收集 atoms + macros + state snapshots
  → 产出 Episode（L1，单次完整轨迹）
  → 多次同任务 episode 累积到阈值后触发 SkillInducer（一次 LLM call）
  → 归纳出 SKILL.md（参数化、控制流、文档）+ atoms（locator）+ rules
  → 写入 skills/<namespace>/<skill-name>/
```

### 4.5 客户上传路径

客户拿到一份打包好的 skill 文件夹（zip），扩展里点「导入 Skill」：

```
ZIP 上传 → 沙箱解压 → 校验：
  - SKILL.md frontmatter Zod schema 通过
  - atoms/*.json locator schema 通过
  - code/*.ts 经过 deno-vm 静态扫描（禁 fetch、禁 eval）
  - rules/*.md 通过敏感词过滤
→ 入 IndexedDB，构建 embedding
→ 立即可用
```

这是产品层最关键的一笔——**Skill 成为客户可上传/可分享/可付费的内容资产**。

---

## 5. 跨系统迁移如何兼顾

跨系统泛化（A 公司 CRM 学到的技能用到 B 公司 CRM）很难做到 100% 自动，但可以做**结构性铺垫**：

1. **Skill 命名以业务域优先，站点次之**：`crm-outbound-call` 而非 `alibaba-crm-dial`。
2. **`sites` 字段支持多 host 模式**：`{ host: "*.crm.com" }`、`{ urlContains: "/customer-detail" }`。
3. **atoms 的 locator 增加 "语义指纹"**：除了 xpath/css，再记一份「按钮文本 + 邻近 label + ARIA 角色」的语义描述。同业 CRM 的"拨打"按钮哪怕 DOM 完全不同，语义指纹大概率匹配。
4. **rules / SKILL.md 文本与具体 selector 解耦**：当 selector 失效时，LLM 凭语义指纹 + SKILL.md 文本可以自己重新定位。
5. **Skill 之间可声明 `extends`**：B 公司 CRM 装一个 `crm-outbound-call@alibaba-fork`，仅覆盖 atoms 部分，文档和流程继承。

这条路 [Skill Learning for Autonomous Web Agents](https://arxiv.org/html/2604.13318v1) 论文里叫 "skill transfer"，他们在 WebArena→Mind2Web 跨域迁移上得到 +18% 提升。

---

## 6. 当前实现的渐进式迁移建议（不立刻执行，仅指方向）

| 阶段 | 改动 | 风险 |
|---|---|---|
| **P0 — 不动** | 当前 manifest 继续作为 atoms 容器 | 0 |
| **P1 — 加壳** | 新增 `skills/<name>/SKILL.md` 包裹 manifest，旧 manifest 作为该 skill 的 atoms.json | 低，纯叠加 |
| **P2 — 加索引** | 引入向量检索（先用 OpenAI text-embedding-3-small，零本地依赖），LLM system prompt 只见召回的 skill | 中，要换 PageAgentCore 注入策略 |
| **P3 — 加归纳** | 录制后跑一次 SkillInducer LLM call，把多 trace 归纳成参数化 SKILL.md | 中，依赖 LLM 质量 |
| **P4 — 加代码** | SKILL.md 支持引用 `code/*.ts`，沙箱执行（deno-vm 或 isolated-vm） | 高，安全模型要重写 |
| **P5 — 上市场** | Skill 上传/分享/计费 | 高，产品+商业 |

每个阶段都能独立交付价值，不必一口气吃下。

---

## 7. 不解决的问题

诚实声明，本架构不直接解决这些：

- **Locator 真正自愈**：仍需视觉模型兜底（路线图二维度，本架构只是把它的接入点准备好）。
- **完全无监督的探索**：当前 explorer 仍然需要人提供"探索意图模板"（见 [docs/recording-task-template.md](./recording-task-template.md)）。Voyager 那种 curriculum 自驱不是本轮目标。
- **Skill 之间的冲突仲裁**：客户传了一个 skill，agent 自学了一个名字相同的，怎么合并？这是 P5 的问题。

---

## 8. 参考资料汇总

**论文**

- [Voyager: An Open-Ended Embodied Agent with Large Language Models](https://voyager.minedojo.org/) — Code-as-Skill 的范本
- [Agent Workflow Memory (arXiv:2409.07429)](https://arxiv.org/abs/2409.07429) — 工作流诱导
- [Skill Learning for Autonomous Web Agents](https://arxiv.org/html/2604.13318v1) — Web 场景下的 skill transfer
- [Agentic Skills — Beyond Tool Use in LLM Agents](https://arxiv.org/html/2602.20867) — 综述
- [Programmatic Skill Induction with Neuro-Symbolic Learning](https://arxiv.org/html/2605.01293v1) — 长程任务的程序化技能
- [Unifying Memory, Skills, and Rules in LLM Agents](https://arxiv.org/html/2604.15877) — L0–L3 知识分层
- [Reinforcement Learning for Self-Improving Agent with Skill Library](https://arxiv.org/html/2512.17102) — RL + skill library
- [LLM Agent with Experience-Driven Memory](https://arxiv.org/html/2510.22732v2) — memory + action simulation

**工程**

- [Anthropic Agent Skills — best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) — SKILL.md 格式权威定义
- [Progressive Disclosure as a System Design Pattern](https://open.substack.com/pub/swirlai/p/agent-skills-progressive-disclosure) — 渐进披露设计哲学
- [Claude Skills Architecture: 4 Layers](https://www.mindstudio.ai/blog/claude-code-skills-architecture-progressive-context-loading/) — 4 层加载机制
- [Browser-use Workflow Use (Show HN)](https://news.ycombinator.com/item?id=44007065) — RPA 2.0 工程实践
- [Skyvern AI](https://github.com/Skyvern-AI/skyvern) — 纯视觉/LLM 路线
- [MineDojo/Voyager (GitHub)](https://github.com/MineDojo/Voyager) — Voyager 参考实现

---

## 9. 一句话结论

> **当前的 JSON manifest 是「单层 atoms 容器」。要承载长期、全面、可分享的业务知识，应该升级为「Skill 包」：以 SKILL.md 为入口（符合 Anthropic Skills 规范）、以 atoms.json 为运动神经、以可选 TS 代码为大脑、以 rules 为约束、以向量检索为路由，并在录制 → 入库之间加一道 LLM 归纳器。这条路径既不抛弃现有资产，也对接到了学术与工业界的事实标准。**

落地方案见 [knowledge-architecture-migration-plan.md](./knowledge-architecture-migration-plan.md)。

Sources:
- [Voyager: An Open-Ended Embodied Agent with Large Language Models](https://voyager.minedojo.org/)
- [Agent Workflow Memory (arXiv:2409.07429)](https://arxiv.org/abs/2409.07429)
- [Skill Learning for Autonomous Web Agents](https://arxiv.org/html/2604.13318v1)
- [Anthropic Agent Skills — best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- [Browser-use Workflow Use](https://news.ycombinator.com/item?id=44007065)
- [Unifying Memory, Skills, and Rules in LLM Agents](https://arxiv.org/html/2604.15877)
