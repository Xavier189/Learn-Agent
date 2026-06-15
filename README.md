# Page Agent

A Chrome extension that turns any business web app (CRM / ERP / 审批 / 报销 …) into an
agent-friendly toolset through **autonomous learning**, then executes user tasks against
that learned toolset across multiple tabs.

## 核心能力

- **🧠 智能学习模式**：Agent 自主探索目标系统，识别可复用的业务语义动作
  （登录、外呼客户、提交审批…），并记录稳定的 locator + 步骤，沉淀为
  `ToolSetManifest`（一份 JSON）。
- **🤖 任务执行模式**：加载 manifest 后，agent 把宏（macro）作为优先工具，复用
  之前学到的稳定路径完成任务；遇到不在 manifest 里的页面，回退到原始 DOM 工具。
- **🙋 人工随时介入**：录制 / 执行过程中 agent 可主动通过 `ask_user` 弹窗向人
  请教，避免在歧义、风险、被卡住时盲猜。
- **📁 知识可固化**：manifest 是普通 JSON，可直接 commit 到代码库或在团队间分发；
  业务系统改版时，重新录一次即可，无需改 agent 代码。

## Monorepo 结构

```
packages/
├── llms/             # @page-agent/llms          OpenAI 兼容 LLM 客户端 + 重试
├── page-controller/  # @page-agent/page-controller  DOM 操作 + 视觉 mask + 稳定 locator
├── core/             # @page-agent/core          PageAgentCore（headless agent 主循环）
├── toolset/          # @page-agent/toolset       Manifest schema / Executor / 编译
├── explorer/         # @page-agent/explorer      Recorder + Explorer 学习模式
├── mcp/              # @page-agent/mcp           MCP 适配（实验性）
└── extension/        # @page-agent/ext           Chrome 扩展（WXT + React 19）
```

`workspaces` 顺序按拓扑顺序排列，`extension` 是入口。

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

## 使用流程（端到端）

1. **侧边栏切到「智能学习」模式**，按表单填好系统名 / 学习范围 / 流程步骤 / 安全
   约束 / 完成标准，点击启动。Agent 在页面上自主操作，把可复用的业务动作沉淀为
   macros。
2. 学习结束后点击 ⬇ 按钮，下载 `*.manifest.json`。
3. **切回 Agent 模式**，通过 📄 按钮加载该 manifest，并打开「启用 manifest」开关。
4. 输入自然语言任务，agent 会优先调用学到的 macros 完成任务；不在 manifest 覆盖
   范围里的步骤，回退到原始 DOM 工具。

详细流程见 [`docs/explorer-executor-guide.md`](docs/explorer-executor-guide.md)。
录制任务模板见 [`docs/recording-task-template.md`](docs/recording-task-template.md)，
CRM 外呼示例见 [`docs/recording-task-example-crm.md`](docs/recording-task-example-crm.md)。

## Manifest 规范

`ToolSetManifest` 的字段定义、宏 / 原子 / 状态的含义、locator fallback 顺序见
[`docs/toolset-spec.md`](docs/toolset-spec.md)。

## 致谢

本项目 fork 自阿里巴巴开源的 [`alibaba/page-agent`](https://github.com/alibaba/page-agent)，
DOM 处理与提示词模板基于 [`browser-use`](https://github.com/browser-use/browser-use)。

## License

[MIT](LICENSE)
