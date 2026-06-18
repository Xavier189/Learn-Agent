# 2026-06-10 PageAgent Content Script 异常处理与验证码工具优化

## 一、Content Script 异常问题

### 问题现象
登录后页面跳转到新 URL，agent 开始执行操作时侧边栏报错崩溃：
```
Something went wrong
Cannot read properties of undefined (reading 'startsWith')
```

### 根因分析

#### Chrome 扩展架构
```
Side Panel（侧边栏）→ chrome.tabs.sendMessage → Background → Content Script → 目标页面 DOM
```

- Side Panel 不能直接操作目标页面 DOM，必须通过 Content Script
- Content Script 由 Chrome 根据 manifest.json 的 `matches` 规则自动注入
- 注入时机：页面 DOM 加载完成后（`runAt: 'document_end'`）

#### 崩溃链路
1. 登录后跳转新页面，Content Script 还没注入完成
2. `chrome.tabs.sendMessage` 报错："Could not establish connection. Receiving end does not exist."
3. `RemotePageController.ts` 的 `sendMessage` catch 返回 `null`
4. 工具代码 `result.message` 对 `null` 取属性 → TypeError
5. 主循环 catch 后 emit error activity，但某些路径导致 `activity.output` 为 `undefined`
6. `App.tsx:151` 对 `undefined` 调用 `.startsWith('❌')` → 崩溃

### 修复方案

#### 1. sendMessage 加重试 + 兜底返回值
文件：`packages/extension/src/agent/RemotePageController.ts`

```typescript
function sendMessage(message, retries = 3, delayMs = 500): Promise<any> {
    return chrome.runtime.sendMessage(message).catch((error) => {
        const msg = error instanceof Error ? error.message : String(error)
        // Content script 未就绪时重试
        if (retries > 0 && msg.includes('Receiving end does not exist')) {
            return new Promise((resolve) =>
                setTimeout(() => resolve(sendMessage(message, retries - 1, delayMs)), delayMs)
            )
        }
        // 返回有效错误对象，不再返回 null
        return { success: false, message: msg }
    })
}
```

关键点：
- 检测 "Receiving end does not exist" 错误时重试（最多3次，间隔500ms）
- 失败时返回 `{ success: false, message }` 而不是 `null`，避免下游 `result.message` 崩溃

#### 2. App.tsx 空值保护
文件：`packages/extension/src/entrypoints/sidepanel/App.tsx`

```typescript
// 第110行：activity.output 可能为 undefined
const match = /Finished macro/.exec(activity.output ?? '')

// 第151行：加 optional chaining
if (!activity.output?.startsWith('❌')) {
```

### Chrome 扩展架构要点

| 概念 | 说明 |
|------|------|
| Manifest | 扩展配置文件，定义权限、content script 注入规则等 |
| Content Script | 注入到目标网页的脚本，能操作页面 DOM |
| Side Panel | 扩展的侧边栏 UI，有 Chrome 扩展 API 权限但不能直接操作其他页面 DOM |
| Background Script | 后台 Service Worker，负责消息中转 |
| `chrome.tabs.sendMessage` | 向指定 tab 的 Content Script 发消息的 API |
| DOM 隔离 | Side Panel 和目标网页是不同进程，DOM 互不可见 |

---

## 二、验证码工具优化

### 迭代过程

| 版本 | 功能 | 问题 |
|------|------|------|
| v1 | 截图识别，返回验证码文本 | agent 需要额外一步调用 input_text 填入，验证码可能过期 |
| v2 | 识别 + 自动填入（findCaptchaInput） | findCaptchaInput 用 Side Panel 的 document，找不到目标页面的输入框 |
| v3 | 识别 + 通过 pageController.inputText 填入 | 需要 agent 传入 fill_index，填入后还需要 agent 再调一次点击登录 |
| v4 | 识别 + 填入 + 点击登录（当前版本） | 一个工具调用内完成全流程 |

### 最终实现

文件：`packages/core/src/tools/index.ts`

```typescript
tools.set('solve_captcha', tool({
    description: 'Recognize captcha text from the current page screenshot, fill it into the specified input field, and click the submit button...',
    inputSchema: z.object({
        fill_index: z.number().int().min(0),    // 验证码输入框 index
        submit_index: z.number().int().min(0),  // 登录按钮 index
    }),
    execute: async function (this: PageAgentCore, input) {
        // 1. 截图（干净版本，无标记）
        const { clean } = await captureViewportAsImage()
        // 2. 视觉模型识别验证码
        const captchaText = await recognizeCaptchaFromScreenshot(clean, config)
        // 3. 通过 pageController 填入（复用已有接口）
        await this.pageController.inputText(input.fill_index, captchaText)
        // 4. 点击登录按钮
        await this.pageController.clickElement(input.submit_index)
        return '✅ Captcha recognized and filled, login button clicked.'
    }
}))
```

### 关键设计决策

1. **识别和填入在同一工具内完成**：避免 LLM 中间思考导致验证码过期
2. **参数由 agent 提供**：agent 能看到页面元素列表，知道哪个是验证码输入框（index）
3. **复用 pageController 接口**：`inputText(index, text)` 和 `clickElement(index)` 已有实现
4. **不暴露识别结果**：返回消息不包含具体验证码文字，避免 agent 误操作

### 截图去标记

验证码识别使用干净截图（隐藏 PageAgent 标记后截取）：

```typescript
async function captureViewportAsImage() {
    const withMarkers = await requestScreenshot()       // 带标记
    await sendToContentScript('hide_highlights')        // 通知 Content Script 隐藏标记
    await new Promise((r) => setTimeout(r, 300))       // 等待渲染
    const clean = await requestScreenshot()             // 干净截图
    await sendToContentScript('show_highlights')        // 恢复标记
    return { clean, withMarkers }
}
```

Content Script 处理隐藏/显示：
```typescript
if (action === 'hide_highlights') {
    document.getElementById('playwright-highlight-container').style.display = 'none'
    document.querySelectorAll('[data-page-agent-ignore]').forEach(el => {
        el.style.display = 'none'
    })
}
```

---

## 三、系统提示词优化

### 问题
agent 不遵守 "不要点击验证码图片" 的指令，反复点击刷新验证码。

### 分析
1. **位置问题**：验证码指令在 `browser_rules` 最后一行，LLM 关注度低
2. **否定式指令效果差**："Never click" 比 "Always use" 难遵循
3. **上下文稀释**：长提示词中关键指令被淹没
4. **模型能力限制**：deepseek-v4-pro 指令遵循能力有限

### 解决方案
重写系统提示词结构，新增独立的 `<captcha_rules>` 章节：

```markdown
<captcha_rules>
CRITICAL — Follow these rules EXACTLY when you see a captcha on the page:

1. Identify the captcha input field index and the login/submit button index.
2. ALWAYS use the solve_captcha tool with both fill_index and submit_index.
3. NEVER click the captcha image directly.
4. If you cannot identify the fields, use ask_user.
</captcha_rules>
```

关键点：
- **位置前置**：放在 `<intro>` 之后，提示词最前面
- **独立章节**：`<captcha_rules>` 视觉上突出
- **CRITICAL 标签**：引起注意
- **肯定式表述**："ALWAYS use" 而不是 "Never click"
- **编号步骤**：清晰易执行

---

## 四、模型配置变更

### Agent 主模型
- 模型：`deepseek-v4-pro-260425`
- Base URL：`https://ark.cn-beijing.volces.com/api/v3`
- API Key：`ark-63fb4511-8450-40e4-b169-0724c19e6e08-8c573`
- 配置位置：`packages/extension/src/agent/constants.ts`（硬编码）

### 验证码识别模型
- 模型：`mimo-v2.5`
- Base URL：`https://token-plan-cn.xiaomimimo.com/v1`
- API Key：`tp-c47vd3efit03him114tn1kph8h90vaav86aj825hjk1ha9pt`
- 配置位置：`.env` 文件（通过 `import.meta.env` 读取）

两个模型独立配置，互不影响。

---

## 五、点击痕迹缩小

将点击后的视觉反馈（trajectory point）缩小到原来的 1/3：

| 属性 | 改前 | 改后 |
|------|------|------|
| 最终半径 | 10px | 3px |
| 动画起始 | 4px | 1px |
| 动画峰值 | 22px | 7px |
| 节点发光 | 6px | 2px |
| 连线粗细 | 1.5px | 0.5px |
| 连线发光 | 3px | 1px |

修改文件：
- `packages/page-controller/src/mask/SimulatorMask.ts`：circle radius 10→3
- `packages/page-controller/src/mask/SimulatorMask.module.css`：animation keyframes 和 filter 值

---

## 六、经验总结

### Content Script 时序问题
- 新页面跳转后 Content Script 可能还没注入完成
- 必须加重试逻辑，不能假设消息一定能送达
- `sendMessage` 的 catch 不能返回 `null`，必须返回有效对象

### 验证码处理原则
- 识别+填入+登录应在同一工具调用内完成，避免 LLM 中间思考导致过期
- agent 提供 DOM index，工具通过 pageController 执行操作
- 工具不能直接操作目标页面 DOM（Side Panel 隔离），必须通过 pageController

### 系统提示词设计
- 关键规则放在提示词最前面
- 用独立章节（如 `<captcha_rules>`）突出重要规则
- 肯定式表述比否定式更有效
- 避免规则之间互相冲突
- 精简其他规则，减少对关键指令的干扰

### 模型选择
- deepseek-v4-pro 在指令遵循上不如 Claude/GPT-4o
- 对精确约束（如"不要点击某元素"）可能不够严格
- 需要通过提示词结构优化来弥补模型能力不足
