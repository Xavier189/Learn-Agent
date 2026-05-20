# 业务工具集规范（ToolSet Manifest Spec）

npm run dev -w @page-agent/ext

**版本：0.1.0  ·  状态：草案（随首批业务场景落地迭代）**

本文档定义 Explorer Agent 产出、Executor Agent 消费的**业务工具集**（Tool Set）的结构与语义。

它不是一个"脚本格式"，而是 **LLM-friendly 的业务能力定义**。它要同时满足两个读者：

- **Executor LLM**：根据任务描述挑选合适的 macro 去调用，失败时能降级到 atom
- **人类工程师**：像读 API 文档一样读懂这个站点能做什么、每个能力的前置和影响是什么，必要时手改 JSON

权威实现：`packages/toolset/src/manifest.ts`（zod schema）。当本文与代码不一致时，**以 schema 为准**并把本文当作 bug 修。

---

## 1. 设计原则

### 1.1 为什么要分两层（Atom / Macro）

GUI 自动化里 LLM 的主要失败模式有两种：

1. **太低层**：给 LLM 一堆 `click_element_by_index` 之类的原子操作，它要自己从 DOM 里"推理业务流程"。每次运行都重新推理一遍，步数多、出错多、token 贵。
2. **太高层**：给 LLM 一个封死的 `do_business_X`，参数化粒度不够时，它没办法适配真实页面的临时变化（弹窗、A/B、权限差异）。

工具集分两层，正好对应这两种失败模式的缓解：

| 层 | 命名风格 | 粒度 | 何时可见 | 失败降级去哪 |
|---|---|---|---|---|
| **Macro**（业务技能） | 业务动词 `dial_customer` | 一段业务流程 | 默认向 LLM 暴露 | 降到 Atom |
| **Atom**（原子操作） | 动作+目标 `click_dial_button` | 一次 DOM 交互 | 默认**不**暴露，通过 `reveal_atoms` 按需披露 | 降到 `click_element_by_index` 等通用工具 |

**渐进式披露**是关键：默认只让 LLM 看到 macro 列表（可能就十几个），上下文干净；只有当 macro 执行失败或任务特别碎时，agent 才拿到 atom 列表。这比"一次性把所有工具塞进 system prompt"的做法能省大量 token，也不会让 LLM 被细节淹没。

### 1.2 为什么 locator 要保存多种形式

一个稳定的 UI 自动化系统必须承受页面微调。我们为每个 atom 保存三种定位器，按优先级退回：

1. **xpath**（`priority: 1`）：结构最精确，DOM 微调时先失败
2. **css**（`priority: 2`）：结构相对宽松，能容忍同级元素顺序变化
3. **anchor**（`priority: 3`）：基于文本/aria/role 的**语义**定位，结构大改但文案不变时还能命中

运行时逐个尝试，找到第一个命中的就用。**不要只存一种**——那样页面稍微改一点，整个 macro 就废了。

### 1.3 状态（state）是"锚点"而不是"断言"

每个 macro/atom 可以声明 `preconditions` 和 `expectedEffect`，字符串里用 `state: customer_detail_loaded` 这样的语法引用 manifest 顶层 `states` 数组里的枚举值。

**状态是一个"自然语言描述的锚点"**，不是严格的机器可判定断言。Executor LLM 读到 `preconditions: ["state: customer_detail_loaded"]` 时，它会自己判断"当前页面是不是处于这个状态"——这个判断 LLM 做比 selector 做**更鲁棒**，因为页面状态很少能被一条 CSS 选择器准确刻画。

所以规则是：**状态名要写成 LLM 能从页面语义里识别出来的描述性短语**，不是内部枚举代号。

### 1.4 什么该记、什么不该记

Explorer 录制的时候有一条核心原则：**只记录"稳定的业务动作"，不记录"为了定位元素的探索行为"**。

应当成为 atom 的：
- 点击拨号按钮、输入手机号、选择通话类型……（业务语义明确的交互）

**不应**成为 atom 的：
- 滚动找元素（这是浏览器手段，不是业务）
- 打开/关闭扩展的 mask（UI 辅助）
- 为了看清楚页面而做的任何点击

录制期 Explorer 的 meta-tools（`begin_macro` / `end_macro` / `annotate_atom` / `snapshot_state`）不进 manifest；只有被标注过的 click/input/select 才会被记为 atom。

---

## 2. Manifest 结构总览

```jsonc
{
  "site": "yxka-open.jd.com/outbound-call",     // 站点稳定标识
  "version": "0.2.0",                             // Manifest 自己的 semver
  "description": "CRM 外呼工作台工具集",
  "states": [                                     // 站点"页面状态"枚举
    "workbench_loaded",
    "customer_detail_loaded",
    "calling",
    "call_ended"
  ],
  "atoms":  [ /* AtomTool[] */ ],
  "macros": [ /* MacroTool[] */ ],
  "createdAt": "2025-05-12T09:30:00Z"
}
```

### 2.1 顶层字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `site` | string | ✅ | 站点+场景的稳定标识。建议格式 `<domain>/<scenario-path>`，不要带 query/hash。同一个 manifest **只服务一个 site**；同站点不同场景分多份 manifest。 |
| `version` | string | ✅ | 本 manifest 的 semver。atom/macro 签名改动 → major；新增能力 → minor；只改 locator/文案 → patch。 |
| `description` | string | - | 给人看的一句话。 |
| `states` | string[] | 默认 `[]` | 本站点会出现的页面状态枚举。**所有被 `preconditions`/`expectedEffect` 引用的 state 必须在这里声明**（否则 `parseManifest` 会 warn）。 |
| `atoms` | AtomTool[] | 默认 `[]` | 原子操作。 |
| `macros` | MacroTool[] | 默认 `[]` | 业务技能。 |
| `createdAt` | ISO-8601 string | - | 导出时间戳。 |

### 2.2 命名约束

所有 `name` 字段（atom / macro）都必须：
- 匹配 `/^[a-z][a-z0-9_]*$/`：小写开头、snake_case
- 在 **atoms 和 macros 合起来**的范围内全局唯一（同名会在 `parseManifest` 时 throw）
- 语义清晰，**不要带站点前缀**（manifest 已经分 site 了，别再 `crm_dial_customer`）

---

## 3. Atom（原子操作）

代表**一次可重放的 DOM 交互**。Executor 只在高层 macro 不足以覆盖时才直接调用 atom。

```jsonc
{
  "name": "click_dial_button",
  "description": "点击客户详情页右上角的拨号按钮",
  "action": "click",
  "locators": [
    { "type": "xpath",  "value": "/html/body/div[1]/main/header/button[2]", "priority": 1 },
    { "type": "css",    "value": "main > header > button.dial-btn", "priority": 2 },
    { "type": "anchor", "value": { "text": "拨号", "tagName": "button", "role": "button" }, "priority": 3 }
  ],
  "params": {
    "type": "object",
    "properties": {},
    "required": []
  },
  "preconditions": ["state: customer_detail_loaded"],
  "expectedEffect": "state: calling",
  "examples": [
    "在客户详情页发起外呼"
  ]
}
```

### 3.1 字段规范

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | snake_case string | ✅ | 动作+目标，例如 `click_dial_button`、`input_phone_number`、`select_call_type`。 |
| `description` | string | ✅ | 一句话描述这个 atom 做什么——**让 LLM 看得懂**。避免技术细节（"点击第三个 button"），写成业务语言。 |
| `action` | `'click' \| 'input' \| 'select' \| 'scroll'` | ✅ | 当前支持的四种动作。运行时通过不同 PageController 方法分发。 |
| `locators` | `Locator[]` | ✅（至少 1 条） | 见 §3.2。 |
| `params` | JSON Schema object | - | 仅 `input`/`select` 需要。见 §3.3。 |
| `preconditions` | string[] | - | 自然语言描述的前置条件，形式建议 `state: <state_name>` 或 `当 <condition>`。 |
| `expectedEffect` | string | - | 自然语言描述的执行后效果。形式建议 `state: <state_name>` 或文字描述。 |
| `examples` | string[] | - | 给 LLM 看的使用场景举例。可选但强烈推荐，能大幅提升工具选择准确率。 |

### 3.2 Locator 定义

```ts
type Locator =
  | { type: 'xpath';  value: string; priority: number }  // 推荐 priority=1
  | { type: 'css';    value: string; priority: number }  // 推荐 priority=2
  | { type: 'anchor'; value: AnchorValue; priority: number }  // 推荐 priority=3

interface AnchorValue {
  text?: string           // 元素的可见文本
  role?: string           // ARIA role
  ariaLabel?: string
  tagName?: string        // 限制 HTML tag，避免误匹配
  nearbySelector?: string // 可选：在某个 CSS 选择器范围内查找，缩小命中集
}
```

**运行时按 priority 升序尝试**（数字小的先试）。`findElementByLocators` 返回首个命中元素以及命中 locator 的 index，用于调试和指标统计（"xpath 命中率 / anchor 兜底率"）。

#### Locator 质量约束

- **至少两种不同 type**：只有 xpath 或只有 css 的 atom，在页面结构微调时毫无抵抗力。Explorer 正常录制会自动加三种；手工编辑时请保持。
- **anchor 中的 text 要选稳定的**：按钮文案、标题、标签。不要选用户数据（姓名、订单号），会在不同录制会话里漂移。
- **尽量避免** style-derived class（`css-1x2y3z`）、auto-generated id（Ember/React 的 `ember123`）。Explorer 的 locator 提取器会自动过滤已知模式，但手工编辑时小心。

### 3.3 Params（JSON Schema）

存成 JSON Schema（OpenAI / MCP tool calling 的事实标准）而不是 zod。运行时会 compile 回 zod 做验证。

`click` 类型的 atom 通常 `params` 为空或省略。`input` 需要 `value`，`select` 需要 `value`（或 `index`）。

```jsonc
// input atom 示例
{
  "name": "input_phone_number",
  "action": "input",
  "params": {
    "type": "object",
    "properties": {
      "value": {
        "type": "string",
        "description": "要输入的手机号，11 位数字",
        "pattern": "^1[3-9]\\d{9}$"
      }
    },
    "required": ["value"]
  },
  "locators": [ /* ... */ ]
}

// select atom 示例
{
  "name": "select_call_type",
  "action": "select",
  "params": {
    "type": "object",
    "properties": {
      "value": {
        "type": "string",
        "enum": ["outbound", "return_call", "follow_up"],
        "description": "通话类型"
      }
    },
    "required": ["value"]
  },
  "locators": [ /* ... */ ]
}
```

**注意**：`params.properties` 里的 schema 必须是**纯 JSON Schema 子集**：`type` / `description` / `enum` / `pattern` / `minimum` / `maximum` / `minLength` / `maxLength` 这些 OpenAI 接受的字段。不要用 `$ref`、`oneOf`、`allOf` 等复杂结构——多数 LLM provider 不支持。

### 3.4 Atom 设计规则（给 Explorer / 手工作者）

> DO

- 一个 atom 对应**一次 DOM 事件**（click 一次、input 一次）。需要多步连续输入（比如拆分的手机号 input）就做成多个 atom 或一个 macro。
- 命名用 `<action>_<target>`：`click_save_button`、`input_search_query`、`select_date_range`。
- description 写成"**这个动作会做什么**"，不是"**怎么做**"。好：`提交新建客户表单`。差：`点击第一个红色按钮`。

> DON'T

- 不要把"滚动到某处再点击"塞进一个 atom。滚动应单独做成 atom（或由 Executor 自动补）。
- 不要跨页面做 atom：一个 atom 的 expectedEffect 如果引起了页面跳转，它自己不应包含跳转后的动作。跳转后再做的事是另一个 atom，由 macro 把它们串起来。
- 不要在 description 里写 locator 相关的话（"点第三个"、"左上角"）——locator 本身已经保存了位置信息，描述要纯业务语言。

---

## 4. Macro（业务技能）

代表**一段完整的业务动作**，由若干 atom/macro 步骤组成。这是 Executor 默认看到的"工具"。

```jsonc
{
  "name": "dial_customer",
  "description": "打开指定客户的详情页并发起外呼，直到进入通话状态",
  "params": {
    "type": "object",
    "properties": {
      "customer_name": {
        "type": "string",
        "description": "客户姓名，用于在列表里识别"
      }
    },
    "required": ["customer_name"]
  },
  "steps": [
    { "kind": "atom", "atom": "click_customer_row", "bindings": { "name": "$customer_name" } },
    { "kind": "atom", "atom": "click_dial_button" },
    {
      "kind": "atom",
      "atom": "click_confirm_dial_dialog",
      "condition": "出现拨号确认弹窗"
    }
  ],
  "preconditions": ["state: workbench_loaded"],
  "expectedEffect": "state: calling",
  "examples": [
    "给张三打电话",
    "拨打客户李四的电话"
  ]
}
```

### 4.1 字段规范

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | snake_case string | ✅ | 业务动词优先。好：`dial_customer`、`submit_order`、`archive_ticket`。差：`do_thing`、`step_1`。 |
| `description` | string | ✅ | 1-2 句业务描述。Executor 选工具时**主要读这里**。 |
| `params` | JSON Schema object | - | 同 §3.3。macro 参数一般是"人话"入参（客户姓名、订单号），而不是 atom 级的 `value`。 |
| `steps` | MacroStep[] | ✅（至少 1 条） | 见 §4.2。 |
| `preconditions` | string[] | - | 同 §3.1。 |
| `expectedEffect` | string | - | 同 §3.1。 |
| `examples` | string[] | - | 强烈推荐，给 Executor 提供自然语言的触发范例。 |

### 4.2 Macro Step

```ts
type MacroStep =
  | { kind: 'atom';  atom:  string; condition?: string; bindings?: Record<string, unknown> }
  | { kind: 'macro'; macro: string; condition?: string; bindings?: Record<string, unknown> }
```

| 字段 | 说明 |
|---|---|
| `kind` | `'atom'` 或 `'macro'`。后者允许 macro 嵌套 macro。 |
| `atom` / `macro` | 引用目标的 `name`。必须在同一个 manifest 里声明过，否则 `parseManifest` 抛错。 |
| `condition` | 自然语言条件。**Executor LLM 自己判断**是否满足。用于"可能出现/可能不出现"的步骤（确认弹窗、权限提示）。 |
| `bindings` | 把 macro 的 param 传给 step。value 可以是字面量，也可以用 `$paramName` 引用 macro 的入参。 |

#### 4.3 Bindings 语法

当前只支持两种绑定 value：

1. **字面量**：`{ "value": "outbound" }` → 直接作为 step 的参数
2. **参数引用**：`{ "value": "$customer_name" }` → 取 macro 调用时的 `customer_name` 入参

不支持表达式、字符串拼接、数组/对象字面量嵌套。需要复杂转换的时候，在业务层（比如把 macro 包一层 TypeScript 函数）做，不要塞进 binding。

#### 4.4 嵌套深度

实现默认允许 **8 层** macro 嵌套，超过抛错（防止手写循环依赖）。可通过 `compileManifest(manifest, { maxMacroDepth: N })` 调整，但 **实际生产建议不要超过 3 层**——读起来就看不懂了。

### 4.5 Macro 设计规则

> DO

- 一个 macro 对应**一个用户说得出口的业务目标**。例子的反面教材：`click_button_sequence_1`（不是业务目标）。
- 步骤数 **3-10** 之间最好。再少没必要包（直接暴露 atom 就行），再多应该拆成两个 macro 串联。
- 用 `condition` 标注"可能出现"的步骤，让 Executor 能应对 A/B、权限差异。
- `expectedEffect` 要写清楚：Executor 会据此判断执行是否成功。

> DON'T

- 不要把 macro 当"脚本"用——不要塞控制流（for 循环、if/else）。需要循环的业务（"给列表里每个客户打电话"）由 Executor LLM 外层编排多次调用同一 macro，不是把循环编进 manifest。
- 不要让 macro 依赖"上次调用后留下来的隐式状态"。每个 macro 调用应当自包含：如果 `dial_customer` 需要从工作台起步，它就应该自己处理"回到工作台"的逻辑（或者在 `preconditions` 里写清楚），而不是假定上一个 macro 刚好留在工作台。

---

## 5. States（状态枚举）

顶层 `states` 是一个字符串数组，声明这个站点会出现的页面状态名。

### 5.1 命名

- snake_case：`workbench_loaded`、`customer_detail_loaded`、`calling`
- 描述**页面状态**而不是**动作过程**：好 `call_ended`，差 `ending_call`
- 状态数量建议控制在 **5-15** 个之间。再少说明没有刻画出站点的流转，再多通常是把"细节变化"也当状态了。

### 5.2 引用格式

在 `preconditions` / `expectedEffect` 字符串里用：

```
state: <state_name>
```

严格格式（冒号、空格都不能省）。`validateReferences` 用正则 `state\s*[:=]\s*([a-z_][a-z0-9_]*)` 扫描，未声明的状态会 `console.warn`——不 throw 是因为早期录制状态可能不完整，不应该因此阻断加载。

复合条件用自然语言表达即可：

```jsonc
"preconditions": [
  "state: customer_detail_loaded",
  "当前客户有可拨打的联系方式"
]
```

两条是 **AND** 关系，Executor 依次检查。

---

## 6. 完整示例

一个最小可运行的 CRM 外呼 manifest：

```jsonc
{
  "site": "yxka-open.jd.com/outbound-call",
  "version": "0.1.0",
  "description": "CRM 外呼工作台工具集 —— 由 Explorer Agent 录制生成",
  "states": [
    "workbench_loaded",
    "customer_detail_loaded",
    "calling",
    "call_ended"
  ],
  "atoms": [
    {
      "name": "click_customer_row",
      "description": "点击客户列表中的一行以打开客户详情",
      "action": "click",
      "locators": [
        { "type": "xpath", "value": "/html/body/div[1]/main/aside/ul/li[1]", "priority": 1 },
        { "type": "css", "value": "aside > ul > li:first-of-type", "priority": 2 },
        { "type": "anchor", "value": { "tagName": "li", "nearbySelector": "aside ul" }, "priority": 3 }
      ],
      "preconditions": ["state: workbench_loaded"],
      "expectedEffect": "state: customer_detail_loaded"
    },
    {
      "name": "click_dial_button",
      "description": "点击客户详情页的拨号按钮",
      "action": "click",
      "locators": [
        { "type": "xpath", "value": "/html/body/div[1]/main/header/button[2]", "priority": 1 },
        { "type": "css", "value": "main > header > button.btn-dial", "priority": 2 },
        { "type": "anchor", "value": { "text": "拨号", "tagName": "button" }, "priority": 3 }
      ],
      "preconditions": ["state: customer_detail_loaded"],
      "expectedEffect": "state: calling"
    },
    {
      "name": "click_hangup_button",
      "description": "挂断当前通话",
      "action": "click",
      "locators": [
        { "type": "xpath", "value": "/html/body/div[2]/div/button[1]", "priority": 1 },
        { "type": "anchor", "value": { "text": "挂断", "tagName": "button" }, "priority": 3 }
      ],
      "preconditions": ["state: calling"],
      "expectedEffect": "state: call_ended"
    }
  ],
  "macros": [
    {
      "name": "dial_customer",
      "description": "打开指定客户的详情页并发起外呼",
      "params": {
        "type": "object",
        "properties": {
          "customer_name": {
            "type": "string",
            "description": "客户姓名"
          }
        },
        "required": ["customer_name"]
      },
      "steps": [
        { "kind": "atom", "atom": "click_customer_row" },
        { "kind": "atom", "atom": "click_dial_button" }
      ],
      "preconditions": ["state: workbench_loaded"],
      "expectedEffect": "state: calling",
      "examples": [
        "给张三打电话",
        "拨打客户李四的电话"
      ]
    },
    {
      "name": "dial_and_hangup",
      "description": "拨打客户电话并立即挂断（用于测试通话线路）",
      "params": {
        "type": "object",
        "properties": {
          "customer_name": { "type": "string" }
        },
        "required": ["customer_name"]
      },
      "steps": [
        { "kind": "macro", "macro": "dial_customer", "bindings": { "customer_name": "$customer_name" } },
        { "kind": "atom",  "atom":  "click_hangup_button" }
      ],
      "preconditions": ["state: workbench_loaded"],
      "expectedEffect": "state: call_ended"
    }
  ],
  "createdAt": "2025-05-12T10:00:00Z"
}
```

---

## 7. 版本演进与兼容性

Manifest 的 `version` 字段独立于 page-agent / site 的版本。

| 变更 | 升级类型 |
|---|---|
| 删除 macro / 删除 atom / 改 name | **major** |
| 改 macro 的 `params`（减字段、改类型） | **major** |
| 改 atom 的 `action`（click 变 input） | **major** |
| 新增 atom / macro | **minor** |
| macro 加**可选** params | **minor** |
| 改 `description` / `examples` | **patch** |
| 改 `locators`（站点 UI 变更导致定位重标） | **patch** |
| 改 `states` 里的字符串（纯 rename）| **major**（`preconditions` 会对不上） |

Executor 在加载时应读取 `version`，对业务层依赖做兼容性检查——如果上层代码写死了 `dial_customer` 的参数名，发 major bump 时要触发人审。

---

## 8. 与运行时的接口

### 8.1 加载

```ts
import { parseManifest, compileManifest } from '@page-agent/toolset'

const manifest = parseManifest(json)               // 校验 schema + 引用完整性
const { tools } = compileManifest(manifest, {
  revealAtomsUpfront: false,                        // 生产：默认隐藏 atoms
  maxMacroDepth: 8,
})
// tools 可直接作为 PageAgentCore 的 customTools 使用
```

### 8.2 Executor 调用

Executor 默认只看到 macros + `reveal_atoms` meta-tool。调用 `reveal_atoms` 后返回所有 atom 的说明，从下一步起 Executor 才能直接调 atom。

atom/macro 的 `examples` 字段会拼进每个工具的 `description`，让 LLM 工具选择更准。

### 8.3 失败处理

- locator 全部失败 → tool call 返回 `❌ No locator matched for atom "xxx"`，Executor 看到后应优先 `reveal_atoms` 看是否有可替代原子，再不行退到内置 `click_element_by_index` 之类的通用工具
- atom `preconditions` 不满足 → 目前不做强制检查（LLM 自己判断）；未来会加入"Executor 在调用前自检前置状态"的 guard

---

## 9. 未覆盖的事项（Roadmap）

下面是我们**明确知道还没做**的事，不在当前规范范围内：

- **异步等待 / retry 语义**：macro 步骤间没有显式的 `waitFor`。目前靠 PageController 内置的 `get_last_update_time` 节流。需要复杂等待逻辑的业务流程，先报问题，我们再加字段。
- **循环 / 批处理**：如上所述，不编进 manifest，由 Executor 外层编排。
- **多站点组合**：一个 manifest 只服务一个 site。跨站点流程（CRM + ERP）目前没有统一表达；Executor 可加载多份 manifest，但 macro 不能跨 manifest 引用。
- **权限 / 可用性声明**：atom 没有"只有管理员可用"之类的角色字段。需要时可用 `preconditions` 的自然语言先顶着。
- **测试与 CI**：没有定义 manifest 自动回归测试的格式。这个会作为独立文档补。

---

## 10. 给 Explorer Agent 和人类编辑者的检查清单

导出/提交一份 manifest 前，逐条过一下：

- [ ] `site` 是稳定标识？不含环境、query
- [ ] `version` 符合 semver，与上版相比的变更类型匹配
- [ ] 所有 atom/macro 的 `name` 是 snake_case，全局唯一
- [ ] 每个 atom 至少 2 种不同 type 的 locator
- [ ] atom/macro 的 `description` 是业务语言，不含 DOM 细节
- [ ] 重要 macro 有至少 2 条 `examples`
- [ ] 所有 `preconditions` / `expectedEffect` 引用的 state 都在顶层 `states` 里
- [ ] 无孤立 atom（未被任何 macro 引用，且自身没有业务意义）——这种 atom 要么删掉，要么给它 `examples` 让 Executor 知道何时直接用
- [ ] macro 嵌套深度 ≤ 3
- [ ] 跑 `parseManifest(json)` 通过，无警告
