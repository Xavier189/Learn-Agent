# Explorer / Executor 端到端验证指南

主链路：**录制 macro → 导出 manifest → 重新加载 → 编译 → 让 Executor 跑同一任务**。

这份指南假设你能在目标页面（例如 CRM 外呼页）上运行任意 JS——可以是 devtools 控制台，也可以是挂在项目构建产物里的一段引导代码。

## 环境准备

```bash
# 在 page-agent 仓库根目录
npm install           # 把 toolset / explorer workspace 链接好（已经做过）
npm run typecheck     # 确认代码没问题
npm run build:libs    # 如果你的目标页面是从 dist 导入，需要先构建
```

源代码模式（vite / website 包内部）不需要 build，直接 import 即可。

## Step 1 — 录制

在目标页面里（比如用浏览器扩展注入，或者在 CRM 页面的 dev 环境里）运行：

```ts
import { PageController } from '@page-agent/page-controller'
import { Explorer } from '@page-agent/explorer'

const pageController = new PageController({ /* 项目已有的配置 */ })
await pageController.init()

const explorer = new Explorer({
    site: 'crm.example.com/outbound-call',
    siteDescription: 'CRM 外呼工作台',
    pageController,

    // 你现有的 LLM 配置
    model: 'claude-sonnet-4-5',
    apiKey: process.env.ANTHROPIC_API_KEY,
    baseURL: 'https://api.anthropic.com/v1',

    // 可选：站点提示，帮助 LLM 定位元素
    extraSystemInstructions: `
拨号按钮通常在页面右上角工具栏，带电话图标。
客户列表在左侧，每行可以点击进入详情。
`,
})

// 开始探索。任务描述不再是"完成 X"，而是"带我录制 X 的操作流程"。
await explorer.agent.run({
    task: '请带我录制 dial_customer macro：打开一个客户详情，点击拨号按钮，直到进入通话状态。',
})

// 录制结束后导出 manifest
explorer.downloadManifest('0.1.0')   // 触发浏览器下载
// 或者拿字符串自己处理
const manifest = explorer.buildManifest('0.1.0')
console.log(JSON.stringify(manifest, null, 2))
```

期望看到的 manifest 形状：

```json
{
  "site": "crm.example.com/outbound-call",
  "version": "0.1.0",
  "states": ["customer_detail_loaded", "calling"],
  "atoms": [
    {
      "name": "click_customer_row",
      "description": "打开客户详情",
      "action": "click",
      "locators": [
        { "type": "xpath", "value": "/html/body/div/main/ul/li[3]", "priority": 1 },
        { "type": "css",   "value": "main > ul > li:nth-of-type(3)", "priority": 2 },
        { "type": "anchor", "value": { "text": "张三", "tagName": "li" }, "priority": 3 }
      ],
      "expectedEffect": "state -> customer_detail_loaded"
    },
    { "name": "click_dial_button", "...": "..." }
  ],
  "macros": [
    {
      "name": "dial_customer",
      "description": "Open a customer detail and initiate the call.",
      "steps": [
        { "kind": "atom", "atom": "click_customer_row" },
        { "kind": "atom", "atom": "click_dial_button" }
      ],
      "expectedEffect": "state -> calling"
    }
  ]
}
```

**录制检查清单：**

- [ ] `states` 数组里包含你 `snapshot_state` 过的名字
- [ ] 每个 atom 至少有一个 xpath locator，大概率会有 anchor（取决于 DOM 文本是否稳定）
- [ ] `macros` 里的 `steps` 顺序和你录制的点击顺序一致
- [ ] Agent 没有把探索流程本身的 ask_user 之类调用污染到 atoms 里（只有真正的 click/input/select 才会记录为 atom）

## Step 2 — 重放验证

在**同一个页面**（或刚刷新过的页面）上加载刚导出的 manifest：

```ts
import { PageController } from '@page-agent/page-controller'
import { PageAgentCore } from '@page-agent/core'
import { compileManifest, parseManifest } from '@page-agent/toolset'

const manifestJson = /* 从下载的 JSON 文件读进来 */
const manifest = parseManifest(manifestJson)   // 会做引用完整性校验

const { tools } = compileManifest(manifest, {
    // 上线后可改回 false —— 调试期允许 LLM 直接用 atoms 更快定位问题
    revealAtomsUpfront: true,
})

const pageController = new PageController({ /* 同配置 */ })
await pageController.init()

const executor = new PageAgentCore({
    model: 'claude-sonnet-4-5',
    apiKey: process.env.ANTHROPIC_API_KEY,
    baseURL: 'https://api.anthropic.com/v1',
    pageController,
    customTools: tools,
    instructions: {
        // 不要再注入 explorer prompt；用默认或你的业务 prompt
        system: '你是 CRM 外呼助手。优先用已知 macro 完成任务。',
    },
})

// 让它跑你之前录制的同一个业务任务
await executor.run({ task: '给张三打电话' })
```

**重放检查清单：**

- [ ] Executor 的日志里应该能看到它**直接调用 `dial_customer`**（一个工具调用搞定），而不是一连串 `click_element_by_index`
- [ ] `pageController.clickByLocators` 成功时走的是 `xpath`（priority 1）；如果页面有轻微变动，会自动退回 `css`，再退回 `anchor`
- [ ] 没有 locator 能解析时，应该看到明确的报错消息而不是静默失败

## Step 3 — 鲁棒性抽查

手动在目标页面做些小改动，看 locator 退回机制是否工作：

| 改动 | 预期 |
|---|---|
| 客户列表多加一行（DOM 位置变了） | xpath 失败 → css 失败 → anchor 按文本 "张三" 命中 ✅ |
| "拨号" 按钮改叫 "呼叫"（文本变了） | xpath/css 命中（结构没变）；anchor 失败 |
| 改一个 data-testid（类名/id 保持） | 都应该稳定 ✅ |
| 把按钮包到新的 div 里（结构变） | xpath 失败；css 看选择器精度；anchor 按文本命中 |

如果所有定位器都失败，Executor 会返回 "No locator matched..." —— 这时 agent 应该调用 `reveal_atoms` 回退到低层 atoms，或者基于 `browser state` 重新观察页面用内置 `click_element_by_index` 补救。

## Step 4 — 常见坑

1. **`site` 字段变化**：manifest 编译时会查 tool 名字唯一性，同一个 manifest 不要混用不同站点的工具。多个站点各自导出各自的 manifest。
2. **macro 嵌套**：compile.ts 默认最大深度 8，超过就抛错。如果你的业务流程需要更深的嵌套，传 `compileManifest(m, { maxMacroDepth: 16 })`。
3. **参数 binding**：目前 macro step 的 `bindings` 用 `$paramName` 语法引用 macro 的入参。没有复杂表达式，需要转换就在业务层做。
4. **状态 enum 不强制**：`preconditions` 和 `expectedEffect` 里引用未声明的 state 只会 warn，不会 throw——录制时 agent 可能漏打快照，人工补一下即可。

## Step 5 — 发现问题后怎么反馈

如果你看到：
- locator 提取错了（比如总是抓到父元素）→ 问题在 `packages/page-controller/src/locator.ts`
- manifest 结构不对 / 校验漏了什么 → 问题在 `packages/toolset/src/manifest.ts`
- macro 执行失败但消息不清楚 → 问题在 `packages/toolset/src/compile.ts`
- 录制时 agent 行为奇怪 → 问题在 `packages/explorer/src/prompt.ts` 或 `tools.ts`

给我具体的 manifest JSON + 页面截图 + 报错消息，我能精准定位。
