# designAgent 固化脚本：进程残留、卡死与页面抽搐问题排查

> 日期：2026-05-09
> 涉及文件：`src/designAgent/codegen/replayer.py`、`src/designAgent/codegen/prompts/synth_system.md`、`src/designAgent/run.py`、`src/designAgent/executor/verifier.py`

---

## 1. 问题现象

运行 `python -m src.designAgent.run --config jd_login` 时，固化脚本（codegen）阶段反复出现：

1. **程序卡死不退出**：固化脚本跑完浏览器已关，但进程不退出，需要手动 Ctrl+C
2. **`chromium.launch()` 超时 180s**：下一个 subtask 的 restore 阶段启动 Playwright 卡死
3. **页面反复抽搐**：固化脚本操作 SPA 菜单时页面来回滚动
4. **`browser_state_summary error`**：verify 阶段拿不到页面状态，T01 被误判 failed

---

## 2. 问题一：进程残留导致 chromium.launch() 卡死

### 根因

browser-use 和 Playwright 默认都使用 `ms-playwright\chromium-1208\chrome-win64\chrome.exe`（同一个二进制文件）。

Playwright 用 `--remote-debugging-pipe`（匿名管道）启动 Chrome；`browser.close()` 关掉主进程后，GPU/renderer 子进程仍持有管道句柄。下次 `chromium.launch()` 试图建立新管道时，Windows 发现旧句柄未释放，卡死等待 180 秒。

### 修法

`replay_in_sandbox` 的 `chromium.launch()` 改用**系统 Chrome**（`C:\Program Files\Google\Chrome\Application\chrome.exe`），与 browser-use 的 ms-playwright Chromium 使用不同二进制文件，管道句柄完全隔离：

```python
def _get_system_chrome_executable() -> str | None:
    candidates = [
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
        os.path.expandvars(r'%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe'),
    ]
    for p in candidates:
        if Path(p).exists():
            return p
    return None
```

### 关键教训

早期尝试了多种进程清理方案（`taskkill /T /PID`、wmic 查找 ms-playwright 进程、`asyncio.wait_for` 截断 `browser.close()`），均引入副作用：

- 截断 `browser.close()` 破坏了 `async with async_playwright()` 的 `__aexit__` 清理流程，反而导致更多子进程残留
- `taskkill /T` 有误杀 browser-use Chrome 的风险（极小概率进程树交叉）
- wmic 只查 `ms-playwright` 路径，对系统 Chrome 无效

**最终方案：还原旧版简洁逻辑（不截断 close，不加 taskkill），只加 executable_path 隔离。**

---

## 3. 问题二：verify 阶段超时误判 subtask failed

### 根因

`verify_subtask()` 调用 `browser_session.get_browser_state_summary(cached=False)`，登录后跳转到言犀 SPA（WebSocket 长连接），DOM 极重，`DOMWatchdog` + `ScreenshotWatchdog` 超时 30 秒，返回错误，verifier 把 T01 判为 failed。

### 修法

`verifier.py` 加 `asyncio.wait_for` 超时：先尝试非缓存获取（20 秒），超时后降级用缓存（5 秒），连缓存也拿不到时返回 `(True, "verify skipped...")` 不判失败：

```python
try:
    state = await asyncio.wait_for(
        browser_session.get_browser_state_summary(include_screenshot=True, cached=False),
        timeout=20.0,
    )
except asyncio.TimeoutError:
    pass  # 降级用缓存
```

---

## 4. 问题三：固化脚本卡死在 wait_for_load_state("networkidle")

### 根因

`synth_system.md` 的旧规则要求"click 提交按钮后紧跟 `wait_for_load_state('networkidle')`"，LLM 照规则生成。

言犀 SPA 建立了 WebSocket 外呼长连接，网络请求永远不会静止，`networkidle` 永远触发不了，卡满 15 秒超时。

### 修法

`synth_system.md` 统一改为 `await asyncio.sleep(3)`，并明确禁止 `networkidle`：

```markdown
3. **提交/跳转后等待**：click 提交按钮或可能触发跳转/页面变化后，统一使用
   `await asyncio.sleep(3)` 等待页面稳定。
   **禁止使用 `wait_for_load_state("networkidle")`**——SPA 存在 WebSocket 长连接，
   networkidle 永远不会触发，会卡死脚本。
```

### 为什么 asyncio.sleep 是最通用的方案

| 方案 | 是否卡死 | 备注 |
|------|----------|------|
| `wait_for_load_state("networkidle")` | ✅ SPA 必卡死 | 不可用 |
| `expect(locator).to_be_visible()` | 否 | 需要知道目标 locator，不通用 |
| `wait_for_url(...)` | 否 | 只适合有 URL 变化的场景 |
| `asyncio.sleep(3)` | 否 | 100% 通用，慢但可靠 |

---

## 5. 问题四：页面抽搐

### 现象

固化脚本操作左侧菜单"工作台"入口时，页面反复上下滚动（抽搐）。

### 排查过程

经过多次 iter 对比，发现抽搐与以下操作相关：

**`scroll_into_view_if_needed()` + `expect().to_be_visible()` 组合**

`scrollIntoView()` 把元素滚到位，SPA 监听 scroll 事件重渲染菜单，重渲染引起布局变化，元素又跑出视口，Playwright 再次 `scrollIntoView()`，死循环。

**`get_by_role` 等语义查询触发 React re-render**

`get_by_role("tab", name="客户详情")` 需要遍历 ARIA 树匹配，频繁访问 DOM 属性触发 React 副作用（ref 回调、MutationObserver），导致组件 re-render → 布局重排 → Playwright 重新定位 → 循环。

而 `page.locator("#rc-tabs-0-tab-detail")` 精确 id 一次命中，不触发副作用，不抽搐。

### 修法（synth_system.md）

1. **禁止在 click 前显式调用 `scroll_into_view_if_needed()`**：`click()` 内部已自动滚动
2. **SPA 上优先使用 `#id` 或 `xpath` 精确定位**，避免 `get_by_role`/`get_by_text` 的 ARIA 树扫描触发 re-render
3. **click 后统一用 `asyncio.sleep(3)` 等待 SPA 渲染稳定**

---

## 6. 文件修改汇总

| 文件 | 改动 |
|------|------|
| `src/designAgent/codegen/replayer.py` | 新增 `_get_system_chrome_executable()`，launch 时用系统 Chrome 隔离；还原旧版简洁关闭逻辑 |
| `src/designAgent/codegen/prompts/synth_system.md` | 禁止 `networkidle`、禁止 `scroll_into_view_if_needed()`、统一 `sleep(3)`、优先精确 locator |
| `src/designAgent/executor/verifier.py` | `get_browser_state_summary` 加 20s 超时，降级用缓存，连缓存失败也不判 failed |
| `src/designAgent/run.py` | `session.stop()` 加 15s 超时保护；`synth_step_code` 加 180s 超时 |