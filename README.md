# Page Agent

A Chrome extension that turns business web apps (CRM / ERP / 审批 / 报销 ...) into
agent-friendly toolsets through **autonomous learning**, then executes user tasks against
that learned toolset across multiple tabs.

## 核心能力

- **智能学习模式（Explorer）**：Agent 自主探索目标系统，识别可复用的业务语义动作
  （登录、外呼客户、提交审批...），用 `begin_macro` / `end_macro` 包裹录制流程，
  沉淀为 `ToolSetManifest`（一份 JSON）。
- **任务执行模式（Executor）**：加载 manifest 后，agent 把宏（macro）作为优先工具，
  复用之前学到的稳定路径完成任务；遇到不在 manifest 里的页面，回退到原始 DOM 工具。
- **渐进式披露**：默认只让 LLM 看到 macro 列表，上下文干净；macro 失败时才通过
  `reveal_atoms` 披露原子操作，省 token 也不让 LLM 被细节淹没。
- **三重定位器降级**：每个 atom 保存 xpath → css → anchor 三种 locator，按优先级
  退回，页面微调时自动适配。
- **人工随时介入**：录制/执行过程中 agent 可主动通过 `ask_user` 弹窗向人请教，
  避免在歧义、风险、被卡住时盲猜。
- **知识可固化**：manifest 是普通 JSON，可直接 commit 到代码库或在团队间分发；
  业务系统改版时，重新录一次即可，无需改 agent 代码。

## 两种运行模式

```
┌──────────────────────┐    ┌──────────────────────────────┐
│  Agent 模式           │    │  Explorer（智能学习）模式      │
├──────────────────────┤    ├──────────────────────────────┤
│ 自由文本任务           │    │ 结构化表单 + 录制 prompt       │
│ MultiPageAgent        │    │ MultiPageExplorer             │
│ + 可选 manifest       │    │ + meta-tools                  │
│                      │    │ → 产出 ToolSetManifest JSON   │
└──────────────────────┘    └──────────────────────────────┘
```

- **Agent 模式**：加载 skill（ZIP 包，含 SKILL.md + atoms.json），输入自然语言任务，
  agent 优先调用 macro 完成任务。
- **Explorer 模式**：填写系统信息和学习目标，agent 在页面上自主操作，录制可复用的
  业务动作为 macro + atom，导出 manifest。

## Monorepo 结构

```
packages/
├── llms/              # @page-agent/llms              LLM 客户端 + 重试
├── page-controller/   # @page-agent/page-controller   DOM 操作 + 视觉 mask + 稳定 locator
├── core/              # @page-agent/core               PageAgentCore（headless agent 主循环）
├── toolset/           # @page-agent/toolset            Manifest schema / Executor / 编译
├── explorer/          # @page-agent/explorer           Recorder + Explorer 学习模式
├── skills/            # @page-agent/skills             Skill 包管理（ZIP 解析/加载）
├── mcp/               # @page-agent/mcp                MCP 适配（实验性）
└── extension/         # @page-agent/ext                Chrome 扩展（WXT + React 19）
```

`workspaces` 顺序按拓扑排列，`extension` 是入口。

## 开发命令

```bash
npm install            # 安装并链接所有 workspace
npm run dev            # 启动扩展开发模式（WXT）
npm run build          # 构建所有 lib + 扩展（zip 产物在 packages/extension/.output/）
npm run typecheck      # 全仓 tsc --noEmit
npm run lint           # ESLint
npm run ci             # 本地复现 CI（lint + format + typecheck + build）
npm run cleanup        # 清理 dist / .output
```

## 加载扩展

1. `npm run build`
2. 打开 `chrome://extensions`，开启「开发者模式」
3. 加载 `packages/extension/.output/chrome-mv3/` 目录

或开发模式（热加载）：`npm run dev`，按提示加载 `.output/chrome-mv3-dev/`。

## 使用流程

### Explorer 录制

1. 侧边栏切到「智能学习」模式，填写系统名、入口 URL、学习目标、流程步骤、安全约束。
2. 点击启动，Agent 在页面上自主操作，用 `begin_macro` / `end_macro` 录制业务动作。
3. 学习结束后下载 `*.manifest.json`（或 `.skill.zip`）。

详细录制模板见 [`docs/recording-task-template.md`](docs/recording-task-template.md)，
CRM 外呼示例见 [`docs/recording-task-example-crm.md`](docs/recording-task-example-crm.md)。

### Agent 执行

1. 切回 Agent 模式，通过 📄 按钮加载 skill ZIP 包，打开「启用 manifest」开关。
2. 输入自然语言任务，agent 优先调用学到的 macros 完成任务；不在 manifest 覆盖
   范围里的步骤，回退到原始 DOM 工具。

### 端到端验证

录制 → 导出 → 重放 → 鲁棒性抽查，完整流程见
[`docs/explorer-executor-guide.md`](docs/explorer-executor-guide.md)。

## Manifest 规范

`ToolSetManifest` 的字段定义、宏/原子/状态的含义、locator fallback 顺序见
[`docs/toolset-spec.md`](docs/toolset-spec.md)。

核心设计：
- **Macro**（业务技能）：一段业务流程，默认向 LLM 暴露，失败时降到 Atom
- **Atom**（原子操作）：一次 DOM 交互，默认不暴露，通过 `reveal_atoms` 按需披露
- **Locator 降级**：xpath（priority 1）→ css（priority 2）→ anchor（priority 3）
- **状态锚点**：`preconditions` / `expectedEffect` 用自然语言描述页面状态，LLM 自行判断

## 文档索引

| 文档 | 说明 |
|------|------|
| [`docs/explorer-executor-guide.md`](docs/explorer-executor-guide.md) | 端到端录制 → 执行验证指南 |
| [`docs/recording-task-template.md`](docs/recording-task-template.md) | Explorer 录制任务配置模板 |
| [`docs/recording-task-example-crm.md`](docs/recording-task-example-crm.md) | 京东外呼 CRM 录制示例 |
| [`docs/toolset-spec.md`](docs/toolset-spec.md) | ToolSetManifest 规范 |
| [`docs/developer-guide.md`](docs/developer-guide.md) | 本地开发指南 |
| [`docs/knowledge-architecture-migration-plan.md`](docs/knowledge-architecture-migration-plan.md) | 从 Manifest 到 Skill 生态的演进计划 |

## 致谢

本项目 fork 自阿里巴巴开源的 [`alibaba/page-agent`](https://github.com/alibaba/page-agent)，
DOM 处理与提示词模板基于 [`browser-use`](https://github.com/browser-use/browser-use)。

## License

[MIT](LICENSE)
