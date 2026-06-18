# `explore.py` 代码逐段解析 + browser-use 可配置项全景

本文分两部分：**(A)** 逐段讲清楚 [`src/autoResearch/explore.py`](src/autoResearch/explore.py:1) 在干什么、每行为什么这么写；**(B)** 把 browser-use 能配置的所有开关列成一张可查的速查表。

---

## A. `explore.py` 逐段解析

### A.1 路径与依赖注入（Line 38–50）
```python
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent   # myAgent/
sys.path.insert(0, str(PROJECT_ROOT / "browser-use"))          # ← 关键
load_dotenv(PROJECT_ROOT / ".env")
from browser_use import Agent, BrowserSession, ChatOpenAI
from browser_use.agent.views import AgentHistoryList, AgentOutput
from browser_use.browser.views import BrowserStateSummary
```
- `browser-use` 是以**源码子目录**形式放在仓库里（`myAgent/browser-use/`），没装 pip 包，所以必须手动 `sys.path.insert` 让 Python 找得到
- `.env` 统一在项目根，`python-dotenv` 把 `DASHSCOPE_API_KEY` 等环境变量加载进进程
- `from __future__ import annotations` 让文件里所有类型注解都延迟求值，方便用 `dict[str, ...]` 这种 3.10+ 的写法

### A.2 LLM / 业务目标 / 产物目录（Line 55–79）
```python
MODEL = os.getenv("DASHSCOPE_MODEL", "qwen3.6-plus")
ROUGH_TASK = """… 粗糙任务描述 …"""
RUN_DIR = artifacts / datetime.now().strftime("%Y%m%d_%H%M%S")
for d in (STEPS_DIR, DOM_DIR, SCREENSHOT_DIR): d.mkdir(parents=True, exist_ok=True)
```
- 用时间戳作为每次跑批的独立目录，避免覆盖，对比多次探索方便
- `ROUGH_TASK` 刻意不写 selector、不写分步指令 —— 这是本实验的**变量**：看 LLM 自由探索时能跑成什么样

### A.3 `on_new_step` —— 每步回调（Line 85–141）
签名固定是 `(BrowserStateSummary, AgentOutput, step_number)`，由 browser-use 源码里 `_handle_post_llm_processing()` 在「LLM 出决策之后、执行 action 之前」调用。

> 这意味着：这里能看到的是 **LLM 基于当前页面想做什么**，而不是"做完之后页面变成了什么"。action 的执行结果要在 `on_done`/`history` 里看。

五个落盘动作：

1. **简化 DOM**
   ```python
   llm_dom = browser_state.dom_state.llm_representation()
   ```
   这是框架给 LLM 看的"伪 HTML"文本，不是真实 DOM。里面的 `[index]` 是临时可交互句柄（每步重算）。

2. **selector_map**
   ```python
   for idx, node in (browser_state.dom_state.selector_map or {}).items():
       selector_map_dump[idx] = {"tag": node.node_name, "xpath": node.xpath,
                                  "attributes": node.attributes, "ax_name": ...}
   ```
   把 index → 原生 DOM 节点的映射落盘。这是后续生成 Playwright 脚本的基础。

3. **page_meta**：URL / title / tabs / 滚动位置

4. **brain + actions**：LLM 的思考 + 本步要执行的动作列表。

5. **控制台日志**：只打一行，方便跑的时候目测进度。

**潜在坑**：
- `node.ax_node` 有时是 `None`，代码用 `getattr + 三元` 兜了 —— 但没兜 `getattr(node, "xpath", None)` 返回 `None` 的情况，好在实测都有值
- 回调里做耗时 I/O 会拖慢整个 Agent，因为 browser-use 是 await 它的；本脚本只写小文件所以没事

### A.4 `on_done` —— 终章回调（Line 144–166）
```python
history.save_to_file(RUN_DIR / "history.json")   # 官方一键导出
summary = { "urls": history.urls(), "action_history": history.action_history(), ... }
```
- `history.save_to_file` 调用的是 `AgentHistoryList.model_dump()`，自动递归序列化 Pydantic 对象、过滤循环引用
- `action_history()` 比 `model_actions()` 多了每步的 `long_term_memory`（LLM 自己记的笔记），**这个字段训 reward 模型很香**

### A.5 主流程（Line 171–200）
```python
llm = ChatOpenAI(
    model=MODEL, api_key=API_KEY, base_url=BASE_URL, temperature=0.0,
    dont_force_structured_output=True,     # Qwen/GLM 不支持 json_schema，关掉强制
    add_schema_to_system_prompt=True,      # 改为在 system prompt 里注入 schema
)

browser_session = BrowserSession(headless=False)   # 全默认，就开个可视窗口

agent = Agent(
    task=ROUGH_TASK, llm=llm, browser_session=browser_session,
    use_vision=True,               # 开启多模态：把截图也喂给 LLM
    max_actions_per_step=4,        # 一个 step 内 LLM 最多批量执行 4 个 action
    register_new_step_callback=on_new_step,
    register_done_callback=on_done,
)
await agent.run(max_steps=30)
```
- `temperature=0` —— 跑批时想让 LLM 尽量确定性，便于复现
- `dont_force_structured_output=True` —— **跟非 OpenAI 模型兼容的必要配置**：Qwen/GLM 的 `response_format=json_schema` 要么不支持要么时灵时不灵
- `max_actions_per_step=4` —— 越大越"激进"（一步里连着做多件事），越小越"谨慎"（每次都等看结果再下一步）。探索类任务建议调小到 2-3

---

## B. browser-use 可配置项全景

按"三大对象 + 两大回调"划分：**LLM**、**BrowserSession/Profile**、**Agent**、**回调**、**skills/tools**。

### B.1 LLM（`ChatOpenAI` / `ChatBrowserUse` / `ChatAnthropic` / …）
| 参数 | 默认 | 说明 |
|---|---|---|
| `model` | — | 模型名（`qwen3.6-plus` / `gpt-4o` / `claude-sonnet-4` …）|
| `api_key` / `base_url` | 从 env | 标准 OpenAI 协议参数 |
| `temperature` | 1.0 | 调 0 用于可复现实验 |
| `dont_force_structured_output` | False | 非 OpenAI 兼容模型必开 |
| `add_schema_to_system_prompt` | False | 配合上条，把 JSON schema 塞进 system prompt |
| `max_retries` / `timeout` | — | 请求级重试与超时 |
| `reasoning_effort` | — | o1/o3/Sonnet-thinking 系列的"推理深度" |

### B.2 `BrowserSession(**BrowserProfile)` —— 最丰富的一层
`BrowserSession` 直接接收 `BrowserProfile` 的所有字段（80+ 项），按类别：

**连接/启动模式**
| 参数 | 说明 |
|---|---|
| `headless` | 有头 / 无头 |
| `executable_path` / `channel` | 指定 Chromium 路径或渠道（chrome / msedge / chrome-canary …）|
| `cdp_url` | 连接已存在的 Chrome（`chrome.exe --remote-debugging-port=9222`），**反检测神器** |
| `use_cloud` + `cloud_browser_params` | 走 browser-use 云端浏览器（内置反爬、验证码自动解）|
| `user_data_dir` | 持久化 profile 目录（保留 cookies / localStorage / 历史），**免重复登录** |
| `storage_state` | Playwright 风格的登录态 JSON 文件，和 `user_data_dir` 二选一 |
| `keep_alive` | 跑完不关浏览器，便于人工接管 |

**浏览器上下文（Playwright 原生透传）**
| 参数 | 说明 |
|---|---|
| `viewport` / `window_size` / `window_position` | 视口/窗口尺寸与位置 |
| `device_scale_factor` | 高 DPI 模拟 |
| `user_agent` | 自定义 UA（配合 cdp_url 对抗指纹检测）|
| `permissions` | 默认授予剪贴板、通知，也可加 geolocation / camera 等 |
| `proxy` | `ProxySettings(server, bypass, username, password)` |
| `accept_downloads` / `downloads_path` | 下载处理 |
| `env` | 浏览器进程的环境变量 |
| `args` / `ignore_default_args` | 追加 / 去除 Chromium CLI flag（例如 `--use-fake-ui-for-media-stream`）|
| `chromium_sandbox` | Docker 里要关掉 |
| `devtools` | 自动开 DevTools 面板（仅 headless=False）|

**browser-use 独有的"智能"开关**
| 参数 | 默认 | 说明 |
|---|---|---|
| `allowed_domains` / `prohibited_domains` | None | 白名单/黑名单，阻止 LLM 跑到敏感站点 |
| `block_ip_addresses` | False | 禁止访问 IP 类 URL（防 SSRF）|
| `disable_security` | False | 关闭 Chrome 安全特性（跨域 / 证书）|
| `deterministic_rendering` | False | 渲染确定性（截图稳定）|
| `enable_default_extensions` | True | 自动装 uBlock / ClearURLs / I-still-don't-care-about-cookies |
| `cookie_whitelist_domains` | `['nature.com','qatarairways.com']` | 不自动处理 Cookie 横幅的站点 |
| `captcha_solver` | True | 云端 CAPTCHA 解算器（仅 use_cloud=True 有效）|
| `demo_mode` | False | 在浏览器里开侧栏实时流 Agent 日志 |
| `highlight_elements` | True | 页面上高亮可交互元素（用于截图）|
| `interaction_highlight_color/duration` | 橙色/1s | 每次操作时闪烁高亮 |
| `paint_order_filtering` | True | 过滤被遮挡元素，不给 LLM 看到点不到的东西 |
| `cross_origin_iframes` | True | 支持跨域 iframe（OOPIF），关掉更稳但会漏元素 |
| `max_iframes` / `max_iframe_depth` | 100 / 5 | iframe 穿透上限 |
| `auto_download_pdfs` | True | 进 PDF viewer 自动下载 |

**时序 / 等待（影响稳定性）**
| 参数 | 默认 | 说明 |
|---|---|---|
| `minimum_wait_page_load_time` | 0.25s | 每次抓 DOM 前至少等这么久 |
| `wait_for_network_idle_page_load_time` | 0.5s | 等网络空闲 |
| `wait_between_actions` | 0.1s | action 之间的间隔（慢站点调到 0.5-1s）|

**录制 / 追踪**
| 参数 | 说明 |
|---|---|
| `record_video_dir` + `record_video_size` + `record_video_framerate` | 录屏 mp4 |
| `record_har_path` | 保存 HAR（网络请求）|
| `traces_dir` | Playwright trace.zip（含 DOM/截图/行为时间线，可在 `trace.playwright.dev` 回放）|

### B.3 `Agent(...)` —— 决策层配置（50+ 项）
按主题归类：

**核心**
| 参数 | 默认 | 说明 |
|---|---|---|
| `task` | — | 业务目标文本 |
| `llm` | ChatBrowserUse | 主 LLM |
| `page_extraction_llm` | =llm | 专门做「读取页面内容」的 LLM（便宜模型即可）|
| `fallback_llm` | None | 主 LLM 挂了自动切换 |
| `judge_llm` + `use_judge` + `ground_truth` | | 评判任务是否成功的独立 LLM |
| `output_model_schema` | None | 指定最终结果的 Pydantic schema，拿强类型结果 |
| `extraction_schema` | None | `extract` 动作的结构化抽取 schema |

**思考与动作**
| 参数 | 默认 | 说明 |
|---|---|---|
| `use_thinking` | True | 是否让 LLM 输出 `thinking` 字段 |
| `flash_mode` | False | 极简模式：只输出 `memory + action`，最快最便宜，但不适合复杂任务 |
| `max_actions_per_step` | 5 | 一步内 LLM 最多批几个动作 |
| `max_steps`（传给 `run()`）| 100 | 总步数上限 |
| `max_failures` | 5 | 连续失败多少次就放弃 |
| `step_timeout` | 180s | 每步总超时 |
| `llm_timeout` | 动态 | 单次 LLM 调用超时（Gemini/Claude 自动调长）|

**视觉**
| 参数 | 默认 | 说明 |
|---|---|---|
| `use_vision` | True | 把截图喂给 LLM |
| `vision_detail_level` | 'auto' | OpenAI 的 `image_detail` = low/high/auto |
| `llm_screenshot_size` | None | 给 LLM 的截图缩放尺寸（Claude Sonnet 自动 1400x850）|
| `sample_images` | None | 额外示例图（few-shot）|
| `generate_gif` | False | 跑完导出一张 GIF 动画 |

**规划与循环检测**
| 参数 | 默认 | 说明 |
|---|---|---|
| `enable_planning` | True | LLM 维护一个 `plan_update` 任务清单 |
| `planning_replan_on_stall` | 3 | 卡壳 N 步自动重规划 |
| `planning_exploration_limit` | 5 | 同一步骤最多探索分支数 |
| `loop_detection_enabled` | True | 检测「反复点击同一东西」死循环 |
| `loop_detection_window` | 20 | 检测窗口大小 |

**消息/上下文管理**
| 参数 | 默认 | 说明 |
|---|---|---|
| `max_history_items` | None | 塞给 LLM 的历史步数上限 |
| `max_clickable_elements_length` | 40000 字符 | 单步 DOM 文本上限，超了就截断 |
| `message_compaction` | True | 自动压缩旧历史 |
| `include_attributes` | 内置清单 | DOM 序列化时要保留的 HTML 属性（`['id','name','placeholder','aria-label','role','alt',...]`）|
| `include_recent_events` | False | 把浏览器事件（新开 tab、对话框）也塞给 LLM |

**提示词定制**
| 参数 | 说明 |
|---|---|
| `override_system_message` | **完全替换**默认 system prompt |
| `extend_system_message` | 在默认 prompt 后追加（更推荐）|
| `include_tool_call_examples` | 是否内嵌动作调用的示例 |
| `calculate_cost` + `pricing_url` | 自动算 token 成本 |

**敏感数据 & 安全**
| 参数 | 说明 |
|---|---|
| `sensitive_data` | `{"password": "xxx", "domain.com": {"key": "value"}}` —— LLM 只看到占位符，真实值在 action 执行时才替换；历史 JSON 里也是占位符 |
| `available_file_paths` | 限定 LLM 能上传/操作的本地文件白名单 |

**其它**
| 参数 | 说明 |
|---|---|
| `initial_actions` | 跳过 LLM 直接执行的开场动作（如自动 `navigate`）|
| `directly_open_url` | True 时从 task 里解析 URL 直接打开，省掉一次 LLM 调用 |
| `file_system_path` | Agent 的虚拟文件系统目录（`todo.md` 等存哪）|
| `save_conversation_path` | 把完整 LLM 对话存到目录，debug 用 |
| `source` | 埋点标识（"cli" / "api" / 自定义）|
| `injected_agent_state` | 从上次中断的 `AgentState` 续跑 |

### B.4 回调与 Hook（5 个挂钩点）
| 挂钩 | 触发时机 | 签名 |
|---|---|---|
| `register_new_step_callback` | LLM 决策完成后、action 执行前 | `(BrowserStateSummary, AgentOutput, step:int)` |
| `register_done_callback` | agent.run() 全部结束 | `(AgentHistoryList)` |
| `register_external_agent_status_raise_error_callback` | 每步前询问外部系统是否出错 | `() -> bool` |
| `register_should_stop_callback` | 每步前问"要不要停" | `() -> bool`（做人工打断很有用）|
| `agent.run(on_step_start=..., on_step_end=...)` | 每步最外层 | `(agent: Agent) -> None`（能拿到 `agent.browser_session` 等一切）|

### B.5 skills / tools（高级扩展）
| 参数 | 说明 |
|---|---|
| `skills=["*"]` / `skill_ids=["login-flow", ...]` | 启用 browser-use 的**预制技能包**（从 `browser-use/skills/` 加载），比如 "open-source"、"google-sheets"，开了之后 LLM 会自动知道怎么用 |
| `tools=Tools()` / `controller=Controller()` | **自定义动作注册表**。用装饰器 `@tools.action("发起外呼")` 就能加一个业务专属动作给 LLM 调用。做特定平台自动化时核心扩展点 |

---

## C. 针对当前项目的建议调参

基于上一轮跑批失败（post-login SPA 加载不出）的教训：

```python
browser_session = BrowserSession(
    # —— 反检测 ——
    cdp_url="http://localhost:9222",     # 连接你自己 --remote-debugging-port 起的 Chrome
    # 或者退而求其次：
    user_data_dir=PROJECT_ROOT / "browser_data/user_data",  # 复用已有登录态
    # —— 时序放宽 ——
    minimum_wait_page_load_time=1.0,
    wait_for_network_idle_page_load_time=2.0,
    wait_between_actions=0.5,
    # —— 录像方便复盘 ——
    record_video_dir=RUN_DIR / "video",
    traces_dir=RUN_DIR / "trace",
    # —— 视口稳定 ——
    window_size={"width": 1920, "height": 1080},
    deterministic_rendering=True,
)

agent = Agent(
    ...,
    sensitive_data={"Aa123456": "<password>"},   # 密码打码
    extend_system_message="当页面长时间 loading，先尝试 page refresh，再尝试 scroll，最后尝试 evaluate JS",
    planning_replan_on_stall=2,                   # 卡 2 步就换策略
    max_actions_per_step=2,                       # 慢一点，稳一点
    save_conversation_path=RUN_DIR / "llm_chat",  # 完整对话落盘
    calculate_cost=True,                          # 看看烧了多少 token
)
```