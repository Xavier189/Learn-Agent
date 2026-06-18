# 可交互对象检测：问题分析与修复记录

> 基于 2026-06-11/12 的调试和分析，记录 PageAgent 可交互对象检测的问题、根因、修复方案及架构级差异。

---

## 一、问题现象

PageAgent 无法识别页面上的大量可交互对象，导致自动化失败。典型案例：

```html
<i data-v-33c11898="" title="电话" class="img phone"></i>
```

这是一个 Vue.js 图标按钮，位于 Element UI 表格操作列中，用户可见但 PageAgent 未标记。

---

## 二、检测链路分析

### PageAgent 检测流程

```
buildDomTree(document.body) 递归遍历
  │
  ├── isElementAccepted()          → 标签白名单/黑名单过滤
  ├── 快速视口检查                  → getBoundingClientRect + offsetWidth/Height
  ├── isInteractiveCandidate()     → 标签名/属性/框架图标 快速判断
  │
  ├── 可见性检查
  │   ├── isElementVisible()       → offsetWidth/Height + visibility + display
  │   └── isFrameworkIconLayoutVisible()  → 宽松版（放宽 offset 检查）
  │
  ├── 顶层元素检查
  │   └── isTopElement()           → elementFromPoint 3点采样
  │       （framework icon 绕过此检查）
  │
  ├── 交互性判断
  │   └── isInteractiveElement()   → 标签名/role/事件/cursor/框架属性
  │
  └── handleHighlighting()         → 父级去重决策
      ├── 父级未标记 → 标记
      └── 父级已标记 → isElementDistinctInteraction() 判断
```

### 关键函数位置

| 函数 | 文件 | 行号 | 作用 |
|------|------|------|------|
| `isFrameworkIconButton` | dom_tree/index.js | 704-722 | 检测 data-v-* + title 的 `<i>` 元素 |
| `isFrameworkIconLayoutVisible` | dom_tree/index.js | 737-742 | 宽松可见性检查（跳过 visibility:hidden） |
| `isElementVisible` | dom_tree/index.js | 684-692 | 严格可见性检查 |
| `isTopElement` | dom_tree/index.js | 1025-1128 | elementFromPoint 遮挡检测 |
| `isInteractiveElement` | dom_tree/index.js | 753-1017 | 详细交互性判断（260行） |
| `handleHighlighting` | dom_tree/index.js | 1491-1533 | 父级去重 + 分配 highlightIndex |
| `isElementDistinctInteraction` | dom_tree/index.js | 1363-1468 | 判断子元素是否独立交互 |

---

## 三、根因分析

### 问题链路

`<i data-v-33c11898="" title="电话">` 的检测过程：

| 步骤 | 检查 | 结果 | 说明 |
|------|------|------|------|
| 1 | `isElementAccepted` | ✅ | `<i>` 不在 deny list |
| 2 | `isFrameworkIconButton` | ✅ | tagName=i, title存在, data-v-* 存在 |
| 3 | `isElementVisible` | ✅ | offsetWidth=16, offsetHeight=16 |
| 4 | `isTopElement` | ❌ | elementFromPoint 未命中，但被 `isIconButton` 绕过 |
| 5 | `isInteractiveElement` | ✅ | isFrameworkIconButton 返回 true |
| 6 | **handleHighlighting** | ❌ | **父级 `<i>` 已被标记，子级被父级去重吞掉** |

### 根因

`handleHighlighting` 第 1498-1506 行的父级去重逻辑：

```javascript
} else {
    // 父级已标记时，只有 "独立交互" 的子元素才会被标记
    if (isElementDistinctInteraction(node)) {
        shouldHighlight = true
    } else {
        shouldHighlight = false  // ← framework icon 在这里被跳过
    }
}
```

`isElementDistinctInteraction` 对 `<i>` 标签返回 `true`（因为 `i` 不在 `dominatedTags` 集合里），但问题在于 **父级 `<i>` 本身也被标记了**，导致子级 `<i>` 进入了这个分支。而 framework icon button 作为独立交互目标，不应该被父级去重逻辑吞掉。

### 为什么 elementFromPoint 也会失败

即使 `isIconButton` 绕过了 `isTopElement` 检查，`elementFromPoint` 对小元素（16x16）的 3 点采样仍有局限：

- 采样点可能落在伪元素（`::before`/`::after`）上
- 被兄弟元素的 z-index 覆盖
- hover 才显示的元素在扫描时 `visibility: hidden`

browser-use 用 Paint Order（CSS 绘制顺序）解决这个问题，但需要 CDP 的 `DOMSnapshot.captureSnapshot` 数据，PageAgent 无法获取。

---

## 四、修复方案

### 改动位置

`packages/page-controller/src/dom/dom_tree/index.js` 第 1498-1506 行

### 改动内容

在 `handleHighlighting` 的父级去重分支中，增加 framework icon button 和 menu container 的例外：

```javascript
} else {
    // Parent *was* highlighted. Only highlight this node if it represents a distinct interaction.
    // Framework icon buttons (e.g. <i title="…" data-v-…>) inside a <button> are
    // independent click targets and must not be swallowed by parent dedup.
    const isIconButton = isFrameworkIconButton(node)
    const role = node.getAttribute?.('role')
    const isMenuContainer = role === 'menu' || role === 'menubar' || role === 'listbox'

    if (isIconButton || isMenuContainer || isElementDistinctInteraction(node)) {
        shouldHighlight = true
    } else {
        shouldHighlight = false
    }
}
```

### 改动原理

| 条件 | 作用 |
|------|------|
| `isFrameworkIconButton(node)` | `<i data-v-* title="...">` 图标按钮独立标记 |
| `isMenuContainer` | menu/menubar/listbox 容器独立标记 |
| `isElementDistinctInteraction(node)` | 保留原有逻辑作为兜底 |

### 改动影响

- **改动范围**：仅 `handleHighlighting` 一个分支，约 6 行
- **影响面**：只影响"父元素已被标记"的场景
- **回归风险**：低。最坏情况是多标记了几个 framework icon

### 注意事项

`isFrameworkIconLayoutVisible` 内部第一行是 `if (!isFrameworkIconButton(element)) return false`，所以 `isFrameworkIconButton(node) || isFrameworkIconLayoutVisible(node)` 中的 `||` 是冗余的，简化为 `isFrameworkIconButton(node)` 即可。

---

## 五、PageAgent vs browser-use 架构差异

### 核心差距

| 维度 | PageAgent | browser-use | 能否弥补 |
|------|-----------|-------------|---------|
| 遮挡检测 | elementFromPoint 3点采样 | Paint Order 矩形并集 | ❌ 需要 CDP |
| 事件检测 | CSS heuristic + HTML 属性 | CDP getEventListeners | ❌ 需要 CDP（React props 部分替代） |
| AX 属性 | hasInteractiveAria（13个属性） | AX Tree 全量数据 | ❌ 需要 CDP |
| React 事件 | 无 | __reactProps$ 提取 | ✅ 页面内 JS 可访问 |
| 可见性 | offsetWidth/Height + visibility | opacity + viewport + 祖先递归 | ✅ getComputedStyle 可用 |

### Chrome 扩展 vs browser-use 优势

| 维度 | Chrome 扩展 | browser-use |
|------|------------|-------------|
| 运行方式 | 常驻浏览器，页面跳转不丢失 | 每次启动独立进程 |
| 启动开销 | 无（已加载） | 需要启动 Python + websocket |
| DOM 操作 | 直接操作，零延迟 | CDP 往返，有网络开销 |
| 用户 UI | Side Panel、Popup、Badge | 无 |
| Tab 管理 | 原生 chrome.tabs API | 通过 Playwright 间接管理 |
| 持久状态 | chrome.storage 跨会话保存 | 需要外部存储 |
| 实时响应 | 可监听 chrome.tabs.onUpdated 等事件 | 轮询或回调 |

### 关于 CDP 能力

Chrome 扩展**可以**通过 `chrome.debugger` API 使用 CDP：

```javascript
chrome.debugger.attach({ tabId: tab.id }, '1.3', () => {
    chrome.debugger.sendCommand({ tabId: tab.id }, 'DOMSnapshot.captureSnapshot', {...})
})
```

但 `chrome.debugger` 会显示调试横幅，需要用户授权，对用户体验有影响。PageAgent 选择不用 CDP 是架构权衡，不是能力限制。

---

## 六、browser-use 检测流程（参考）

```
CDP 三层数据获取
  ├── DOM.getDocument           → DOM 树
  ├── Accessibility.getFullAXTree → 无障碍树
  └── CSS.getComputedStyleForNode → 计算样式
      │
      ├── Paint Order 排序
      │   └── PaintOrderRemover + RectUnionPure
      │       → 精确判断哪个元素在最上层
      │
      ├── is_interactive() 判断
      │   ├── CDP getEventListeners（事件监听器）
      │   ├── React __reactProps$（框架事件）
      │   ├── AX tree 属性（role/name/focusable等）
      │   ├── 标签名（button/input/a/select等）
      │   └── cursor: pointer
      │
      ├── 可见性过滤
      │   └── 所有祖先 opacity/visibility 递归检查
      │
      └── 输出去重 + 序列化
```

---

## 七、已知限制与未来方向

### 无法通过纯 JS 弥补的差距

1. **Paint Order**：需要 CDP `DOMSnapshot.captureSnapshot` 的 paintOrder 数据
2. **CDP getEventListeners**：页面内 JS 无法调用此 API（React props 可部分替代）
3. **AX Tree 全量属性**：需要 CDP `Accessibility.getFullAXTree`

### 可以立即做的改进

1. ✅ **framework icon 父级去重修复**（已实施）
2. **React __reactProps$ 检测**：在 isInteractiveElement 中增加 React 事件检测级别
3. **opacity 可见性检查**：isElementVisible 增加 opacity: 0 排除
4. **isDisabled 前置排除**：在 isInteractiveElement 入口统一排除 pointerEvents: none

### 架构级改进（需要评估）

- 通过 `chrome.debugger` API 获取 CDP 数据（有用户体验代价）
- 或在 content script 中注入 CDP 客户端（技术复杂度高）

---

## 八、调试技巧

### 检查元素是否被检测到

```javascript
// 找到目标元素
const icon = document.querySelector('i[data-v-33c11898][title="电话"]')

// 检查可见性
const style = getComputedStyle(icon)
console.log('display:', style.display)
console.log('visibility:', style.visibility)
console.log('opacity:', style.opacity)
console.log('offsetWidth:', icon.offsetWidth)
console.log('offsetHeight:', icon.offsetHeight)

// 检查是否被遮挡
const rect = icon.getBoundingClientRect()
const centerX = rect.left + rect.width / 2
const centerY = rect.top + rect.height / 2
const topEl = document.elementFromPoint(centerX, centerY)
console.log('elementFromPoint:', topEl)
console.log('是否同一个:', topEl === icon || icon.contains(topEl))

// 检查祖先是否有 data-page-agent-ignore 或 aria-hidden
let el = icon
while (el) {
    if (el.dataset?.pageAgentIgnore === 'true') console.log('IGNORED:', el)
    if (el.getAttribute('aria-hidden') === 'true') console.log('ARIA HIDDEN:', el)
    el = el.parentElement
}
```

### 检查 React 事件绑定

```javascript
const element = document.querySelector('your-selector')
const keys = Object.keys(element)
const reactKey = keys.find(k => k.startsWith('__reactProps$'))
if (reactKey) {
    const props = element[reactKey]
    console.log('React props:', props)
    console.log('onClick:', props.onClick)
}
```
