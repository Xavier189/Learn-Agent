# browser-use 点击外呼按钮无效修复

## 日期
2026-05-08

## 问题现象
- 使用 browser-use agent 点击京东智能外呼平台的拨号按钮（`<img />` 元素），高亮框正确出现在按钮位置，但点击后无任何反应
- 计时器始终为 00:00:00，拨号未发起
- 用真实鼠标点击同一按钮则拨号成功

## 排查过程

### 1. 确认坐标正确
- 日志显示 `[tools] 🖱️ Clicked img`，说明元素定位无误
- browser-use 的高亮框（highlight_interaction_element）亮在正确位置，排除 DPR/坐标错位问题

### 2. 分析 browser-use 的点击实现路径
`_click_element_node_impl`（在 `default_action_watchdog.py` 中）的完整流程：

```
1. get_element_coordinates() → 获取元素 CSS 坐标
2. 转为 quads 格式
3. 计算中心点 (center_x, center_y)
4. _check_element_occlusion() → 用 document.elementFromPoint(x,y) 检查遮挡
5a. 如果被遮挡 → fallback 到 JS: this.click()  ← 问题所在
5b. 如果未遮挡 → CDP Input.dispatchMouseEvent (mouseMoved → mousePressed → mouseReleased)
```

### 3. 定位根因：JS `this.click()` 的 isTrusted=false

**关键差异**：

| 方式 | 事件来源 | isTrusted | 效果 |
|------|---------|-----------|------|
| 真实鼠标点击 | 操作系统输入 | true | 正常拨号 |
| CDP dispatchMouseEvent | 浏览器输入系统 | true | 等同真实鼠标 |
| JS element.click() | 脚本调用 | **false** | 被前端忽略 |

京东外呼平台使用 React/Ant Design 框架，其事件处理机制会检查 `event.isTrusted`。当 `isTrusted=false` 时，事件被忽略，拨号不触发。

### 4. 为什么会走 JS fallback？

`_check_element_occlusion` 使用 `document.elementFromPoint(x, y)` 检查坐标处的实际元素。对于 `<img>` 这种子元素，如果其父容器上方有透明的交互层（overlay/tooltip 层等），`elementFromPoint` 返回的不是 img 本身也不是其祖先，导致 occlusion 判定为 true，进入 JS fallback。

occlusion 检查的核心逻辑：
```javascript
let isClickable = this === elementAtPoint ||
    this.contains(elementAtPoint) ||
    elementAtPoint.contains(this);
```
如果 elementAtPoint 既不是 img，也不包含 img，也不被 img 包含 → 判定为遮挡。

## 修复方案

### 修改文件
`browser-use/browser_use/browser/watchdogs/default_action_watchdog.py`

### 修改内容
移除 occlusion 时的 JS click fallback，**始终使用 CDP 坐标点击**：

**修改前**（约第 874-900 行）：
```python
# Check for occlusion before attempting CDP click
is_occluded = await self._check_element_occlusion(...)

if is_occluded:
    self.logger.debug('🚫 Element is occluded, falling back to JavaScript click')
    # ... JS this.click() fallback ...
    await cdp_session.cdp_client.send.Runtime.callFunctionOn(
        params={'functionDeclaration': 'function() { this.click(); }', ...}
    )
    return None

# Perform the click using CDP (element is not occluded)
try:
    # dispatchMouseEvent ...
```

**修改后**：
```python
# Check for occlusion before attempting CDP click
is_occluded = await self._check_element_occlusion(...)

if is_occluded:
    self.logger.info(f'🚫 Element (backendNodeId={backend_node_id}) is occluded at ({center_x:.1f}, {center_y:.1f}), but still using CDP coordinate click (isTrusted=true)')

# Perform the click using CDP coordinate dispatch (works for both occluded and non-occluded)
try:
    self.logger.info(f'👆 CDP click at x={center_x:.1f} y={center_y:.1f} (backendNodeId={backend_node_id}, occluded={is_occluded})')
    # dispatchMouseEvent ...
```

### 修改原理
- CDP `Input.dispatchMouseEvent` 直接注入浏览器输入系统，产生的事件 `isTrusted=true`
- 不需要关心 DOM 层面的遮挡关系，因为浏览器会按坐标将事件派发给正确的渲染层
- 即使 `elementFromPoint` 返回的不是目标元素，CDP 坐标点击也能正确触发事件冒泡链

## 同时添加的诊断日志
- `📐 Element rect`：显示元素的 CSS 坐标和尺寸
- `👆 CDP click at`：显示实际点击坐标、backendNodeId、是否被遮挡

## 注意事项
- 此修改移除了 occlusion 场景的 JS fallback，对于某些确实需要穿透遮挡层点击的场景，CDP 坐标点击可能会点击到遮挡层而非目标元素
- 但对于绝大多数场景（尤其是 React/Vue 应用），CDP 坐标点击比 JS click 更可靠
- "no quads"（无法获取坐标）场景仍保留 JS fallback，因为没有坐标无法发 dispatchMouseEvent

## 经验总结
1. **isTrusted 是关键**：现代前端框架（React 17+、Vue 3+）广泛使用 Pointer Events 和 isTrusted 检查，JS 脚本调用的 `.click()` 越来越不可靠
2. **CDP dispatchMouseEvent ≈ 真实鼠标**：它通过浏览器的输入管道注入事件，产生完整的 pointer/mouse/click 事件链，且 isTrusted=true
3. **occlusion 检查是双刃剑**：elementFromPoint 在复杂 UI（多层 overlay、tooltip）中容易误判，导致不必要的 JS fallback
4. **高亮正确 ≠ 点击有效**：高亮只是画了个框，不代表后续的 click 事件链完整执行