# 知识架构演进计划：从 Manifest 到 Skill 生态

> 状态：落地路线图（2026-05-26）
> 配套文档：[knowledge-architecture-survey.md](./knowledge-architecture-survey.md)（理论与调研）
> 适用范围：Page Agent 项目从 v1（JSON manifest）演进到 v2（Skill 包 + 检索 + 归纳）的工程路径

---

## 1. 总体路线（5 个 Phase，每个独立可交付）

```
v1 (现在)             v2.P1            v2.P2           v2.P3           v2.P4           v2.P5
ToolSetManifest  →   Skill 壳  →     向量检索  →    归纳器    →   代码沙箱   →    Skill 市场
                     纯叠加          换注入路径      新 LLM call    deno-vm        产品+商业
                     0 风险          中风险         中风险          高风险          高风险
```

每 Phase 的契约：
1. **不打破前一阶段已发布的 manifest/Skill**——升级永远是叠加。
2. **每 Phase 结束 typecheck/build/lint 全绿，扩展能 reload 跑通**。
3. **每 Phase 有可演示的客户价值点**——不是技术债迁移。

---

## 2. Phase 1：Skill 壳（叠加层，2-3 天）

**目标**：让现有 manifest 能被一个 SKILL.md 包起来，agent 看到的不是 raw JSON，而是带文档的 Skill；旧 manifest 仍然可加载。

### 2.1 新增 package：`@page-agent/skills`

```
packages/skills/
├── package.json
├── src/
│   ├── schema.ts              # SkillFrontmatter Zod schema
│   ├── parser.ts              # parseSkillFolder(path|zip)
│   ├── registry.ts            # SkillRegistry — in-memory store
│   ├── compiler.ts            # skillToTools(skill) — 复用现有 compileManifest
│   └── index.ts
└── tests/
```

**SkillFrontmatter Zod 定义**（关键字段）：

```ts
export const skillFrontmatterSchema = z.object({
  name: z.string().regex(/^[a-z0-9][a-z0-9-]{0,63}$/),
  description: z.string().min(1).max(1024),
  version: z.string().regex(/^\d+\.\d+\.\d+/),
  sites: z.array(z.object({
    host: z.string().optional(),
    hostPattern: z.string().optional(),  // glob: *.crm.com
    urlContains: z.string().optional(),
  })).min(1),
  businessDomain: z.string().optional(),
  preconditions: z.array(z.string()).default([]),
  expects: z.array(z.string()).default([]),
  parameters: z.record(z.string(), z.object({
    type: z.enum(['string', 'number', 'boolean']),
    required: z.boolean().default(false),
    enum: z.array(z.unknown()).optional(),
    description: z.string().optional(),
  })).default({}),
  provenance: z.object({
    source: z.enum(['agent-explored', 'human-uploaded', 'imported']),
    recordedAt: z.string().datetime(),
    inducedFrom: z.number().int().nonnegative().optional(),
    selfVerified: z.boolean().default(false),
  }),
})

export interface ParsedSkill {
  frontmatter: SkillFrontmatter
  bodyMarkdown: string
  atoms: AtomTool[]              // 复用 packages/toolset 的 AtomTool
  // P4 才填：codeFiles, ruleFiles, exampleFiles
}
```

### 2.2 Skill 文件结构（v2.P1 简化版）

```
skills/
└── crm.alibaba/                          # namespace = 来源租户/客户
    └── outbound-call/
        ├── SKILL.md                       # frontmatter + Markdown body
        └── atoms.json                     # 完整复用现有 atom schema
```

注意：v2.P1 还**不引入** `code/`、`rules/`、`examples/`，先把壳子跑通。

### 2.3 SkillRegistry & compiler

```ts
class SkillRegistry {
  scan(dir: string): Promise<ParsedSkill[]>
  loadFromZip(zip: Blob): Promise<ParsedSkill>
  resolve(siteUrl: string): ParsedSkill[]      // 按 sites 过滤
  byName(name: string): ParsedSkill | null
}

function skillToTools(skill: ParsedSkill, ctx: CompileContext): {
  customTools: PageAgentTool[]
  systemInstructions: string                   // 把 SKILL.md body 拼进去
}
```

**实现要点**：`skillToTools` 内部调现有 [compileManifest()](../packages/toolset/src/compile.ts)（把 atoms 包装成最小 manifest 即可），把 SKILL.md body 加到 systemInstructions 里。这样**完全不动 PageAgentCore 代码**。

### 2.4 扩展层接入

[packages/extension/src/agent/MultiPageAgent.ts](../packages/extension/src/agent/MultiPageAgent.ts) 和 [useAgent.ts](../packages/extension/src/agent/useAgent.ts)：
- 新增 `loadedSkills: ParsedSkill[]` 状态（与 `loadedManifest` 并存）。
- 新增 sidepanel 上传入口：`SkillsLoader.tsx`，接受文件夹（ZIP）或 manifest（自动包成 skill）。
- 旧的 manifest 加载路径**保留**，内部转换：manifest → 一个临时 skill（namespace=`legacy`，name=site）。

### 2.5 验证

- 上传一份现有 manifest，扩展自动包成 skill，行为与之前一致。
- 上传一个手写的 skill ZIP（含 SKILL.md + atoms.json），agent 加载后能调用其中的 atoms。
- typecheck 全绿，`npm run build` 产物正常。

---

## 3. Phase 2：向量检索（路由层，3-4 天）

**目标**：从「整 manifest 塞进 system prompt」改为「URL+任务命中后召回 top-K skill」。这是支持 100+ skill 的前提。

### 3.1 Embedding 实现选择

**推荐方案**：先调云端 OpenAI `text-embedding-3-small`（512 维，便宜，一次性），缓存到 IndexedDB，按 skill version 失效。

> 不推荐本地 ONNX：bundle 体积 +10MB，wasm 启动慢，扩展环境调试痛苦。等真有客户要离线再说。

### 3.2 SkillRouter 接口

```ts
class SkillRouter {
  constructor(
    private registry: SkillRegistry,
    private embedder: Embedder,        // 注入便于换实现
  )
  async route(input: {
    siteUrl: string
    taskDescription: string
    topK?: number                       // 默认 5
  }): Promise<ParsedSkill[]>
}
```

路由流程：
1. `registry.resolve(siteUrl)` 按 site pattern 过滤候选。
2. 候选若 ≤ topK，全部返回（无需 embedding）。
3. 否则对 task description 计算 embedding，与候选 description embedding 余弦相似度，取 top-K。

### 3.3 PageAgentCore 注入策略改造

[packages/core/src/PageAgentCore.ts](../packages/core/src/PageAgentCore.ts)：在 `execute(task)` 入口前，先调 SkillRouter：

```ts
async execute(task: string) {
  if (this.skillRouter) {
    const matched = await this.skillRouter.route({
      siteUrl: await this.pageController.getCurrentUrl(),
      taskDescription: task,
    })
    // 把 matched 的 customTools + systemInstructions 临时合并进当前会话
    this.applySkillContext(matched)
  }
  // 原有 loop 不变
}
```

### 3.4 UI：Skill 召回面板

sidepanel 顶部加一行 chip：「本任务召回了 3 个 skill」，点开能看到具体哪几个，置信度多少。这是**对客户极重要的可解释性**——他们要看到 AI 是基于哪些技能在做事。

### 3.5 验证

- 准备 20+ 个 skill，跑同一个 CRM 任务，确认召回的是正确的 3-5 个。
- 比较「不召回（旧）」vs「召回」的 system prompt 字数，应有 5-10x 缩减。
- 召回错误时 agent 应能 fallback 到原始 DOM 工具。

---

## 4. Phase 3：归纳器（工作流诱导，3-5 天）

**目标**：从「录到就入」改为「多次 episode 归纳成稳定 skill」，对应 [Agent Workflow Memory](https://arxiv.org/abs/2409.07429) 的核心思想。

### 4.1 Episode 数据模型

```ts
interface Episode {
  id: string
  task: string
  taskParameters?: Record<string, unknown>     // 用户提供的参数（如 customerId）
  trace: HistoricalEvent[]                     // 完整 history
  recordedAtoms: RecordedAtom[]
  outcome: 'success' | 'failure' | 'partial'
  selfVerified: boolean
  recordedAt: string
}
```

存储在 IndexedDB 的 `episodes` store，按 task description embedding 索引。

### 4.2 归纳触发条件

满足以下任一时触发归纳：
- 同一 task 模式（embedding 相似度 > 0.85）的 episode 累积 ≥ 3 条。
- 用户主动点「归纳成 Skill」按钮。

### 4.3 SkillInducer

```ts
class SkillInducer {
  async induce(episodes: Episode[]): Promise<{
    skill: ParsedSkill
    confidence: number
  }>
}
```

实现：调一次 LLM（同当前用的模型即可），prompt 大致：

> 这里有 3 个相似任务的执行轨迹。请归纳出：
> 1. 共同的步骤骨架
> 2. 哪些是任务参数（应抽象成 skill parameter）
> 3. 哪些步骤可能需要分支（条件判断）
> 4. 适用的业务规则
> 输出 SKILL.md 的 frontmatter（YAML）+ body（Markdown）+ atoms（保留 episode 中所有 locator）

### 4.4 自验证

归纳完成后，让 agent 用新 skill 在录制环境复跑一次原任务，pass 才标记 `selfVerified: true` 并入库。

### 4.5 UI：「归纳成 Skill」面板

历史 session 列表里每个 session 加一个「→ 归纳为 Skill」按钮。多选 3+ 后弹出归纳预览（diff 模式），用户确认后入库。

### 4.6 验证

- 用 CRM 外呼任务录 3 条 episode（不同客户 ID），触发归纳，得到一个参数化 skill。
- 加载该 skill 跑第 4 个客户，应该一次成功（self-verify pass）。

---

## 5. Phase 4：代码沙箱（控制流升级，5-7 天）

**目标**：让 SKILL.md 能引用 `code/*.ts`，里面写复杂控制流（条件、循环、错误重试），在沙箱里执行。

### 5.1 沙箱选择

候选：

| 方案 | 优点 | 缺点 |
|---|---|---|
| **iframe + postMessage** | 浏览器原生隔离 | 调用 PageController 要桥 |
| **Web Worker + sandbox CSP** | 性能好 | 没有完整 console |
| **[deno_emit](https://github.com/denoland/deno_emit) + eval** | TS 原生 | 启动重 |
| **[QuickJS-emscripten](https://github.com/justjake/quickjs-emscripten)** | JS 解释器，能 cancel/abort | 不支持 TS（需先 transpile） |

**推荐**：QuickJS-emscripten。可以暂停/恢复/超时杀，扩展环境验证过可用。Skill 的 TS 通过 SWC 在加载时 transpile 成 JS。

### 5.2 沙箱可见的 API

```ts
interface SkillRuntimeContext {
  page: {
    click(locator: Locator): Promise<void>
    inputText(locator: Locator, text: string): Promise<void>
    waitFor(state: string, timeoutMs?: number): Promise<void>
    getDom(): Promise<DomSnapshot>
  }
  callSkill(name: string, params: Record<string, unknown>): Promise<unknown>
  log(message: string): void
  // 故意不暴露：fetch、XMLHttpRequest、chrome.*、document.*
}
```

### 5.3 静态扫描

加载 skill 时用 [oxc-parser](https://github.com/oxc-project/oxc) AST 扫描禁用 API：
- 禁：`fetch`, `XMLHttpRequest`, `eval`, `new Function`, `import()`
- 禁：访问 `globalThis.chrome`、`globalThis.document`
- 禁：`while (true)` 无 break

扫不通过的 skill 直接拒绝加载，UI 显示具体违规行号。

### 5.4 验证

- 上传一个含 `dial-with-retry.ts`（重试 3 次）的 skill，能跑通。
- 上传一个含 `fetch('http://evil.com')` 的恶意 skill，应被拒绝并 UI 提示。

---

## 6. Phase 5：Skill 市场（产品层，时间另论）

**目标**：客户可上传/分享/下载 skill 包；可选商业化。

### 6.1 关键能力

- Skill 包签名（防篡改）。
- 市场后端（不在本仓——是单独后端项目）。
- 浏览器内 Skill 浏览/搜索/一键安装。
- 客户私有 namespace（公司内部 skill 不外发）。

### 6.2 与本项目的接口

只需在扩展里加一个「Skill Hub」面板，调后端 API 列出/下载 zip → 走 Phase 1 的 `loadFromZip` 路径即可。市场的存在不需要重构核心代码。

---

## 7. 跨系统迁移：贯穿所有 Phase 的设计原则

不是单独 Phase，而是 P1-P5 中**始终遵守**的几条设计原则：

| 原则 | 落实位置 |
|---|---|
| Skill 命名以业务域优先 | P1 schema 强制 `business-domain` 字段（建议必填） |
| `sites` 支持多 host pattern | P1 schema 已设计 |
| atoms 增加语义指纹（按钮文本+ARIA+邻近 label） | P1 录制阶段补，存到 atoms.json |
| Skill `extends` 机制 | P3 加，归纳器可以选择 fork-and-override |
| 跨站点 skill 测试集 | P3 起，跑「A 公司学到 → B 公司能跑」的回归 |

---

## 8. 关键决策与权衡（已做 vs 待定）

### 已做决策

- **采用 Anthropic Skills 文件格式**（SKILL.md + frontmatter + 多文件）：业界事实标准，工具链生态最好。
- **保留 atoms.json**：locator 数据是录制的核心产出，不要重新发明。
- **Hybrid（Markdown + 可选代码）**：纯 Markdown 表达力不够，纯代码客户写不动。
- **向量检索用云端 embedding**：先简单，必要时再加本地。
- **沙箱用 QuickJS**：能 abort/timeout，扩展验证过。

### 待定（需要后续决策）

| 议题 | 选项 | 决策时机 |
|---|---|---|
| Skill 是否走 git 版本控制 | a) 文件夹本地存 b) git 子仓 c) IndexedDB | P1 落地前 |
| Embedding 是否客户端可控 | a) 强制云端 b) 提供 BYO API key 选项 | P2 |
| 归纳器是否能编辑现有 skill | a) 只能新增 b) 可 patch 旧 skill bumping version | P3 |
| 沙箱是否暴露异步并发 | a) 串行 b) 限制并发数 c) 任意 | P4 |
| 市场后端语言/架构 | 待定 | P5 |

---

## 9. 风险与回退

| 风险 | 兆候 | 回退策略 |
|---|---|---|
| Embedding 召回不准 | 客户反馈「我明明有 skill 但 agent 不用」 | 加可解释面板（Phase 2.4），允许手动 pin skill |
| 归纳器产出垃圾 SKILL.md | self-verify 失败率 > 30% | 归纳变成 human-in-the-loop（用户必须 review 后才入库） |
| 沙箱被绕过 | 安全审计发现 | 立即关 P4 入口，回退到纯 Markdown skill |
| 客户上传的 skill 互相冲突 | 同名 skill 报错 | namespace 强制，UI 显示冲突让用户选 |

---

## 10. 度量指标（每 Phase 结束时检查）

- **P1**：上传一份 manifest，能转成 skill 跑通。新建一份 hand-written skill 也能跑通。
- **P2**：100 个 skill 入库，单次任务 system prompt token 数 ≤ 旧 manifest 的 1/10。召回准确率 > 80%。
- **P3**：3 条 episode 归纳出的 skill，在第 4 条同类任务上 self-verify 通过率 > 70%。
- **P4**：QuickJS 沙箱跑 100 个 skill 不出 OOM/卡死；恶意 skill 100% 被静态扫描拦截。
- **P5**：客户从市场下载一个 skill 到使用，全流程 ≤ 30 秒。

---

## 11. 不在本计划内的事（明确边界）

- ❌ 视觉 locator 自愈 — 路线图二维度独立项目，本计划只准备接入点
- ❌ 多模态兜底（截图喂模型）— 同上
- ❌ Curriculum 自驱探索 — Voyager 那套，留给路线图二
- ❌ 数据脱敏管线 — 路线图六维度
- ❌ 私有化部署 — 路线图六维度

---

## 12. 一句话执行优先级

> **先做 P1（壳）和 P2（检索）——这两步加起来不到一周，就能把当前 demo 升级成「客户上传 Skill / 100+ skill 不爆 prompt」的形态，已经能讲商业故事。P3/P4/P5 按客户反馈节奏再推。**
