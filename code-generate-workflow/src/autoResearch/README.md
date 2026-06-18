# autoResearch — browser-use 探索路径输出能力调研

> 目的：给 Agent 一个**粗糙的业务目标**，让它自动探索网页，同时把「看到什么 / 想什么 / 做什么」全程落盘，作为后续自动化学习的原始语料。

## 一、browser-use 的输出能力速查

browser-use 的 `Agent` 内部在「感知 → 思考 → 行动」每一步都会产生结构化数据，框架通过以下 4 类接口暴露出来：

### 1. 回调（构造 Agent 时传入）
| 参数 | 签名 | 时机 | 典型用途 |
|---|---|---|---|
| `register_new_step_callback` | `(BrowserStateSummary, AgentOutput, step_number) -> None` | 每步 LLM 出决策后、执行 action 前 | 落盘 DOM、LLM 思考、动作意图 |
| `register_done_callback` | `(AgentHistoryList) -> None` | 全部跑完 | 一次性导出历史 / 生成报告 |
| `register_should_stop_callback` | `() -> bool` | 每步前 | 外部打断 |

### 2. Hook（调用 `agent.run()` 时传入）
- `on_step_start(agent)` / `on_step_end(agent)`：拿到 `agent` 实例本身，可读 `agent.state` / `agent.browser_session` / `agent.history` 做任意定制。

### 3. 历史对象 `AgentHistoryList`（`agent.history`）
跑完直接可用，核心方法：

| 方法 | 返回 | 说明 |
|---|---|---|
| `save_to_file(path)` | — | **一键**把完整历史 dump 成 JSON |
| `urls()` | `list[str]` | 每一步页面 URL |
| `action_names()` | `list[str]` | 每步动作名（go_to_url / click / input_text …） |
| `model_actions()` | `list[dict]` | 每步动作完整参数 + 交互的 DOM 元素 |
| `action_history()` | `list[list[dict]]` | 动作 + 交互元素 + long_term_memory 三合一 |
| `model_thoughts()` | `list[AgentBrain]` | 每步 thinking / memory / next_goal |
| `extracted_content()` | `list[str]` | 所有 action 返回的文本结果 |
| `errors()` / `has_errors()` | — | 错误日志 |
| `screenshot_paths()` / `screenshots()` | 路径 / base64 | 每步截图 |
| `final_result()` / `is_successful()` | — | 最终产物 / 是否成功 |

### 4. 主动拉取（任何时刻调）
```python
state = await agent.browser_session.get_browser_state_summary()
# state.dom_state.llm_representation()  -> LLM 看到的简化 DOM 文本
# state.dom_state.selector_map          -> {index: EnhancedDOMTreeNode}
# state.url / state.title / state.tabs / state.screenshot / state.page_info
```

## 二、每一步到底能拿到什么

回调参数 `BrowserStateSummary` 的字段：
- `url`, `title`, `tabs`
- `dom_state.llm_representation()` —— **关键**：一段带 `[index]` 交互索引的伪 HTML 文本，正是 LLM 做决策时"看"到的 DOM（已做可见性/可交互性裁剪，比原始 HTML 小 10-100 倍）
- `dom_state.selector_map` —— index → `EnhancedDOMTreeNode`，含 `xpath` / `attributes` / `node_name` / `ax_node.name` / bbox，足以反推原生选择器
- `screenshot`（base64）、`page_info`（滚动/视口）、`pending_network_requests`、`pagination_buttons`、`closed_popup_messages`

`AgentOutput` 字段（LLM 当步输出）：
- `thinking` —— LLM 的内心独白
- `evaluation_previous_goal` —— 对上一步的评估（success/failed + 原因）
- `memory` —— 跨步记忆
- `next_goal` —— 本步目标
- `action: list[ActionModel]` —— 一批要执行的动作（click/input_text/scroll/go_to_url/get_dropdown_options/…）

此外，完整历史 `AgentHistory.state` 里存的是 `BrowserStateHistory`：`url`, `title`, `tabs`, `screenshot_path`, `interacted_element: list[DOMInteractedElement]`（每个动作真正点到的元素 xpath + hash + ax_name）。**这就是你想要的"探索路径"。**

## 三、本目录的 Demo

[`explore.py`](src/autoResearch/explore.py:1) 做的事：

1. 用**粗糙的 task 描述**启动 Agent（见 `ROUGH_TASK`，不给具体 selector/步骤）
2. 通过 `register_new_step_callback` 每步落盘：
   - `dom/step_XXX.llm.txt`   — LLM 看到的简化 DOM
   - `dom/step_XXX.selector_map.json` — 每个可交互元素的 xpath + attrs
   - `steps/step_XXX.json`    — URL/title + LLM 思考 + 选中的 action
3. 通过 `register_done_callback` 落盘：
   - `history.json`           — 官方完整历史（可 `AgentHistoryList.load_from_file` 回读）
   - `summary.json`           — urls / action_names / errors / extracted_content / action_history
   - `screenshot_paths.json`  — 每步截图路径

### 运行
```cmd
cd src\autoResearch
python explore.py
```
产物目录：`src/autoResearch/artifacts/<时间戳>/`

## 四、结论（回答原问题）

**能，browser-use 可以输出非常丰富的探索路径数据**，而且颗粒度覆盖从"原始 DOM 节点 + xpath"到"LLM 的每一个思考"：

| 你想要的 | 在哪拿 |
|---|---|
| 页面 DOM / HTML 结构 | `BrowserStateSummary.dom_state.llm_representation()`（简化版，LLM 视角）+ `selector_map`（含原生 xpath / 属性）|
| 原始完整 HTML | 不直接提供，但可在 hook 里 `await browser_session.cdp_client_for_target(...).send.Runtime.evaluate({"expression": "document.documentElement.outerHTML"})` 自己取 |
| 探索路径（每步做了啥） | `agent.history.action_history()` / `model_actions()` / `urls()` |
| LLM 思考过程 | `agent.history.model_thoughts()` 或回调里的 `AgentOutput.thinking` |
| 交互元素精确定位 | `AgentHistory.state.interacted_element[i]` → `DOMInteractedElement.x_path` |
| 视觉快照 | `screenshot_paths()` / `screenshots()`（base64）|
| 一键全量导出 | `agent.history.save_to_file("history.json")` |

**下一步可以做的事**：
- 把多次探索的 `action_history` + `selector_map` 聚合，自动生成稳定 selector 的 Playwright 脚本（browser-use 源码里有个被注释掉的 `save_as_playwright_script`，可以自己实现）
- 用 `llm_representation()` + `thinking` 训一个业务域专用的"路径预言家"
- 在 `on_step_end` 里加自定义的页面状态指纹，做探索去重 / 环检测