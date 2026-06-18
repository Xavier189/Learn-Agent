# Browser-Use 截图决策机制：LLM 不接收 SOM 标记截图

> 日期：2026-05-07
> 发现场景：通过 patch 拦截 agent/service.py 的 `get_model_output` 方法，dump 出发给 LLM 的完整 messages

## 核心结论

**browser-use 发给 VLLM 做决策的截图是干净的原始截图，没有任何 SOM（Set-of-Marks）标记框。**

LLM 的决策依据是：
1. **干净截图** — 无标注的页面截图（`data:image/png;base64,...`）
2. **文本形式的 DOM 元素列表** — 带 `[index]<tag attr=val />` 格式的交互元素树

## 代码追踪路径

### 截图生成流程

```
agent/service.py: step()
  └─ _prepare_context()
       └─ browser_session.get_browser_state_summary(include_screenshot=True)
            └─ [事件总线] BrowserStateRequestEvent
                 └─ dom_watchdog.py: on_BrowserStateRequestEvent()
                      ├─ _capture_clean_screenshot()  ← 截图任务
                      │    └─ ScreenshotEvent → screenshot_watchdog.py
                      │         └─ remove_highlights() 后再 CDP captureScreenshot
                      └─ _build_dom_tree_without_highlights()  ← DOM任务
```

关键点：`screenshot_watchdog.py` 第56行，截图前**主动移除**浏览器内的 JS highlight：
```python
# Remove highlights BEFORE taking the screenshot
await self.browser_session.remove_highlights()
```

### 截图传递给 LLM 的路径

```
browser_state_summary.screenshot（干净截图 base64）
  └─ message_manager/service.py: create_state_messages() 第471行
       └─ screenshots.append(browser_state_summary.screenshot)
            └─ AgentMessagePrompt(screenshots=screenshots)
                 └─ get_user_message() 第450行
                      └─ ContentPartImageParam(image_url=f"data:image/png;base64,{screenshot}")
```

**全程无任何 highlight/SOM 处理环节。**

### `create_highlighted_screenshot` 的真实用途

`browser-use/browser_use/browser/python_highlights.py` 中的 `create_highlighted_screenshot` 和 `create_highlighted_screenshot_async` **不参与主 agent 决策循环**，仅用于：

1. 设置 `BROWSER_USE_SCREENSHOT_FILE` 环境变量时保存调试截图
2. 外部代码显式调用（如我们的 `src/autoResearch/labE00/capture.py`）

### System Prompt 描述与实际行为不一致

System prompt 第64-67行写道：
> `<browser_vision>` ... screenshot of the current page with bounding boxes around interactive elements

但实际代码中并没有在发送给 LLM 的截图上画框。这是 prompt 描述与代码实现的不一致。

## 关键文件位置

| 文件 | 作用 |
|------|------|
| `browser-use/browser_use/agent/service.py` ~L1062 | step 主流程，`_prepare_context` 后获得 browser_state_summary |
| `browser-use/browser_use/agent/message_manager/service.py` ~L471 | 将 screenshot 组装进 LLM messages |
| `browser-use/browser_use/agent/prompts.py` ~L436-458 | AgentMessagePrompt 将 screenshot 转为 image content part |
| `browser-use/browser_use/browser/watchdogs/dom_watchdog.py` ~L377-407 | 并行捕获干净截图和构建 DOM |
| `browser-use/browser_use/browser/watchdogs/screenshot_watchdog.py` | 截图前 remove_highlights |
| `browser-use/browser_use/browser/python_highlights.py` L409-467 | create_highlighted_screenshot（不参与主流程） |

## 如何拦截生成 SOM 截图

### 拦截点

最佳拦截点：`agent/service.py` 的 `_prepare_context()` 返回后（约第1062行），此时 `browser_state_summary` 同时包含 `screenshot` 和 `dom_state.selector_map`。

```python
# 在 agent/service.py 的 step() 方法中，_prepare_context 返回后
from browser_use.browser.python_highlights import create_highlighted_screenshot_async

if browser_state_summary.screenshot and browser_state_summary.dom_state.selector_map:
    som_b64 = await create_highlighted_screenshot_async(
        screenshot_b64=browser_state_summary.screenshot,
        selector_map=browser_state_summary.dom_state.selector_map,
        cdp_session=await self.browser_session.get_or_create_cdp_session(),
    )
    # som_b64 即为带 SOM 标记的截图 base64
    # 可替换 browser_state_summary.screenshot 或单独保存
```

### 如果要启用 SOM 截图的最简改法

在 `agent/service.py` 的 `_prepare_context()` 方法中，第1087行获取到 `browser_state_summary` 之后，插入 5 行代码将 screenshot 替换为 SOM 版本：

```python
# 在第1087行之后插入：
if browser_state_summary.screenshot and browser_state_summary.dom_state.selector_map:
    from browser_use.browser.python_highlights import create_highlighted_screenshot_async
    browser_state_summary.screenshot = await create_highlighted_screenshot_async(
        screenshot_b64=browser_state_summary.screenshot,
        selector_map=browser_state_summary.dom_state.selector_map,
        cdp_session=await self.browser_session.get_or_create_cdp_session(),
    )
```

下游的 `message_manager`、`prompts` 全部自动适配——它们只读 `browser_state_summary.screenshot`。

### 可行性分析

**✅ 完全可行，原因：**
1. `create_highlighted_screenshot_async` 已经是现成的、经过测试的函数
2. `BrowserStateSummary.screenshot` 是普通 dataclass 字段，可直接赋值
3. 此时 `selector_map` 已经构建好，数据齐全
4. 不影响任何其他模块（history 存盘、cloud events 等都读同一个字段）

**⚠️ 需要注意的点：**
1. **性能**：`create_highlighted_screenshot` 用 PIL 在 Python 侧画框，对于几百个元素约增加 50-200ms/步，通常可接受
2. **Prompt 一致性**：当前 system prompt 已经声称有 bounding boxes，加上 SOM 后反而让 prompt 与实际一致了
3. **Token 成本**：SOM 截图比干净截图稍大（多了彩色标记），但 PNG 压缩后差异不大（约增加 10-20%）
4. **可选性**：建议做成 Agent 初始化参数 `use_som_screenshot: bool = False`，不影响默认行为

### 改动量总结

| 维度 | 评估 |
|------|------|
| 改动文件数 | 1 个（`agent/service.py`） |
| 改动行数 | 5-8 行 |
| 风险 | 极低（利用现有函数，不改架构） |
| 可回退 | 一个 if 开关即可 |
| 效果验证 | dump patch 已有，直接看截图是否带框 |

## 现有 dump patch 的位置

`research/src/dump_llm_messages.patch` 在 `get_model_output` 中（URL替换之后、LLM 调用之前）dump 了完整 messages，验证了上述结论。dump 出的 `screenshot_00.png` 确实是无标注的干净截图。