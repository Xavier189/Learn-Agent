# PageAgent 工作记录

## 日期：2026-06-09

---

## 一、环境搭建

### 1.1 项目结构
- 单仓库（monorepo）：npm workspaces
- 核心包：`packages/core`（Agent 核心）、`packages/llms`（LLM 客户端）、`packages/page-controller`（DOM 操作）
- 扩展：`packages/extension`（Chrome 扩展，WXT + React 19）

### 1.2 运行方式
```bash
npm install          # 安装依赖
npm run dev          # 启动开发（WXT dev server）
```
产物路径：`packages/extension/.output/chrome-mv3-dev/`

### 1.3 加载扩展
Chrome → `chrome://extensions` → 开发者模式 → 加载已解压的扩展程序 → 选择 `.output/chrome-mv3-dev/`

---

## 二、验证码识别工具（solve_captcha）

### 2.1 架构决策

**核心问题**：工具代码（`tools/index.ts`）运行在 Side Panel，但标记元素在目标页面 DOM 中。

**解决方案**：通过消息通信让 Content Script 执行 DOM 操作。

```
Side Panel                        Content Script (isolated world)
    │                                    │
    ├─ message: hide_highlights ──→  隐藏标记
    ├─ CAPTURE_SCREENSHOT ──→ background 截图
    ├─ message: show_highlights ──→ 恢复标记
```

### 2.2 修改的文件

| 文件 | 改动 |
|------|------|
| `packages/core/src/tools/index.ts` | 添加 `solve_captcha` 工具、截图函数、Vision API 调用 |
| `packages/extension/src/entrypoints/background.ts` | 添加 `CAPTURE_SCREENSHOT` 消息处理 |
| `packages/extension/src/agent/RemotePageController.content.ts` | 添加 `hide_highlights` / `show_highlights` 处理 |

### 2.3 截图流程
1. 截图（带标记）
2. 发消息给 Content Script 隐藏标记
3. 等待 300ms（浏览器重渲染）
4. 截图（纯净版）
5. 发消息给 Content Script 恢复标记
6. 用纯净版调用视觉模型识别验证码

### 2.4 验证码识别提示词
```
图片中包含一个验证码。请仅返回验证码的最终答案，不要任何解释、不要标点、不要前后缀。规则：
1) 字符验证码（字母/数字混合）：原样输出（保留大小写）。
2) 算式验证码（如 '9+4=?' 或 '2 × 3='）：返回计算结果（如 '13' 或 '6'）。
3) 中文/英文文字描述题：返回最简短的答案。
如果图片里有多处文字，仅识别看起来像验证码的那一处。
```

---

## 三、环境变量注入

### 3.1 问题
`.env` 文件在项目根目录，但扩展的 Vite 配置在 `packages/extension/`，Vite 找不到 `.env`。

### 3.2 解决方案
在 `packages/extension/wxt.config.js` 中配置：
```js
envPrefix: ['LLM_', 'JD_YXKA_', 'CLOURGE_'],
envDir: resolve('..', '..'),  // 指向项目根目录
```

### 3.3 使用方式
在代码中通过 `import.meta.env.LLM_API_KEY` 读取。

### 3.4 .env 配置示例
```env
LLM_MODEL_NAME=mimo-v2.5
LLM_API_KEY=your-api-key
LLM_BASE_URL=https://api.example.com/v1

# 业务系统配置（按需添加）
JD_YXKA_USERNAME=agentClaw
JD_YXKA_PASSWORD=Aa123456
JD_YXKA_url=https://yxka-open.jd.com/signin
```

---

## 四、系统提示词设计原则

### 4.1 不要在系统提示词中写具体工具名
```
❌ 错误：If a captcha appears, use the `solve_captcha` tool
✅ 正确：When you encounter a problem, always check the available tools first
```

LLM 通过 tool schema 自动发现可用工具，不需要系统提示词告诉它。

### 4.2 能力问题 vs 选择题
```
能力问题（做不了某事）→ 先查工具
选择题（不确定选哪个）→ 问用户
```

### 4.3 模仿人工操作
```
Mimic human behavior: before typing into a field, click it first.
Perform actions in the order a human would.
```

### 4.4 避免矛盾指令
系统提示词中不能有矛盾的指令，LLM 会困惑。例如不能同时写"查工具"和"问用户"。

---

## 五、API 调用格式

### 5.1 OpenAI 兼容格式
```typescript
const response = await fetch(`${baseURL}/chat/completions`, {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    'Authorization': `Bearer ${apiKey}`,
  },
  body: JSON.stringify({
    model: modelName,
    max_tokens: 4096,
    messages: [{
      role: 'user',
      content: [
        { type: 'text', text: prompt },
        { type: 'image_url', image_url: { url: `data:image/png;base64,${base64}` } },
      ],
    }],
  }),
})
```

### 5.2 注意事项
- `baseURL` 已包含 `/v1` 时，不要再拼 `/v1/messages`
- 测试 API 格式：写测试脚本验证，不要盲猜
- `max_tokens` 设为最大值 4096

---

## 六、PageAgent DOM 标记

### 6.1 注入的元素
| 元素 | 标识 | 说明 |
|------|------|------|
| 高亮容器 | `#playwright-highlight-container` | 包含所有 `[0]` `[1]` 标记和覆盖层 |
| 模拟遮罩 | `[data-page-agent-ignore]` | 操作路径动画、光标等 |

### 6.2 隐藏方式
通过 Content Script（isolated world）操作目标页面 DOM：
```typescript
chrome.tabs.sendMessage(tabId, { type: 'PAGE_CONTROL', action: 'hide_highlights' })
```

### 6.3 关键发现
- Side Panel 的 `document` 和目标页面的 `document` 是不同的
- 不能在 Side Panel 中直接操作目标页面的 DOM
- 必须通过消息通信让 Content Script 执行

---

## 七、调试经验

### 7.1 验证 API 格式
写测试脚本验证，不要盲猜：
```js
// test-vision-api.js
async function testOpenAIFormat() {
  const response = await fetch(`${BASE_URL}/chat/completions`, { ... })
  console.log('Status:', response.status)
}
```

### 7.2 验证 DOM 元素
在浏览器控制台运行脚本检查注入的元素：
```js
console.log('Container:', document.getElementById('playwright-highlight-container'))
console.log('Mask:', document.querySelectorAll('[data-page-agent-ignore]').length)
```

### 7.3 验证隐藏效果
手动执行隐藏命令，确认视觉效果：
```js
document.getElementById('playwright-highlight-container').style.display = 'none'
document.querySelectorAll('[data-page-agent-ignore]').forEach(el => el.style.display = 'none')
```

### 7.4 检查构建产物
确认代码是否生效：
```bash
grep -r "LLM_API_KEY" packages/extension/.output/
```

---

## 八、业务系统配置

### 8.1 设计原则
- 通用方案：换系统只改 `.env`
- 按需注入：有配置才显示
- 不存储在代码中：发给别人时清空 `.env`

### 8.2 注入方式
在 `useAgent.ts` 中构建 `siteCredentials` 提示词，通过 `instructions.system` 传给 Agent。

---

## 九、常见问题

| 问题 | 原因 | 解决方案 |
|------|------|----------|
| Vision API 404 | URL 重复 `/v1` | 检查 `baseURL` 是否已包含 `/v1` |
| 截图有标记 | `hideHighlights()` 在错误的 document 中执行 | 通过消息通信让 Content Script 执行 |
| Agent 不用工具 | 系统提示词矛盾 | 删除"问用户"相关指令 |
| .env 不生效 | `envDir` 未指向项目根目录 | 配置 `envDir: resolve('..', '..')` |
| 扩展加载失败 | 选错目录 | 选择 `.output/chrome-mv3-dev/` |
