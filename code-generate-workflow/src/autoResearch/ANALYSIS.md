# 产物详细解析 — `artifacts/20260424_100225/`

本次跑批：给出粗糙任务（登录 JD 营销开放平台 → 进入外呼工作台），让 browser-use Agent 自主探索。本文件把每一类产物**展开解剖**，说明每个字段的语义和用途。

---

## 0. 总体目录

```
artifacts/20260424_100225/
├── history.json              # 314 KB  —— 官方完整历史（权威原始数据）
├── summary.json              #  15 KB  —— 人类友好的摘要
├── screenshot_paths.json     #   4 KB  —— 每步截图的磁盘路径
├── dom/                      # 每步 2 个文件 × 26 步 = 52 个
│   ├── step_001.llm.txt           # LLM 看到的「简化 DOM 伪 HTML」
│   └── step_001.selector_map.json # index → {tag, xpath, attributes, ax_name}
├── steps/                    # 每步 1 个 JSON × 26 步
│   └── step_001.json              # url + brain(思考) + actions(动作)
└── screenshots/              # 空（截图由 browser-use 存到系统 TEMP，见下方路径）
```

本次 Agent 跑了 **27 步**（history 里含第 0 步的初始 navigate），耗时 **570 秒**，`is_successful=false`（登录成功了，但后续工作台页面持续加载失败未能进入）。

---

## 1. `steps/step_XXX.json` —— 探索路径的核心

这是我在 `register_new_step_callback` 里手工精简写入的文件。**每一步就是一个这样的 JSON**，包含三块：

### 1.1 `page` —— 当步浏览器客观状态
```jsonc
"page": {
  "step": 1,
  "url": "https://yxka-open.jd.com/signin",
  "title": "yxka-open.jd.com/signin",
  "tabs": [ {"url": "...", "title": "...", "target_id": "D245", "parent_target_id": null}, ... ],
  "pixels_above": 0,
  "pixels_below": 0   // 表示页面滚动位置
}
```
- `target_id` 是 CDP 标签 ID（取尾 4 位），能跨步追踪同一个 Tab
- `pixels_above/below` 表示视口上方/下方还有多少像素内容，用于判断是否要滚动

### 1.2 `brain` —— LLM 的内心戏（最有价值）
```jsonc
"brain": {
  "thinking": "I have successfully landed on the JD marketing open platform...",
  "evaluation_previous_goal": "Successfully navigated... Verdict: Success",
  "memory": "Currently at login page... Credentials to use: username agentClaw...",
  "next_goal": "Fill the username and password fields with the provided login credentials."
}
```
| 字段 | 语义 | 用途 |
|---|---|---|
| `thinking` | 完整推理链（为什么要这么做）| 训练 / 蒸馏自己的「路径规划模型」最关键的监督信号 |
| `evaluation_previous_goal` | 对上一步结果的自检（Success/Failed + 理由）| 错误恢复语料、判断是否偏离目标 |
| `memory` | 跨步工作记忆（自己写给下一步的笔记）| 观察 Agent 怎么记状态 |
| `next_goal` | 当步本轮要达成的小目标 | 聚类后可生成「业务子任务」词典 |

### 1.3 `actions` —— LLM 决策要执行的动作
```jsonc
"actions": [
  { "input": { "index": 1, "text": "agentClaw", "clear": true } },
  { "input": { "index": 3, "text": "Aa123456", "clear": true } }
]
```
- 一步可能包含多个 action（本次跑批 `max_actions_per_step=4`）
- `index` 对应同步骤的 `selector_map` 里的 key（见 §2.2），两者 join 起来就能得到「语义动作 → 具体 xpath」的配对

### 1.4 完整动作词表（本次跑批出现过的）
从 `summary.json → action_names` 汇总：
```
navigate, input, click, wait, scroll, evaluate, done
```
各自语义（来自 browser-use `tools/`）：
- `navigate` — 打开 URL
- `input` — 向 index 对应元素输入文本（带 `clear`）
- `click` — 点击 index
- `wait` — 等 N 秒
- `scroll` — 滚动
- `evaluate` — **LLM 自己写 JS** 注入执行（第 22 步用了，说明它在尝试绕过卡死）
- `done` — 结束任务（带 `text`、`success`、`files_to_display`）

---

## 2. `dom/` —— 每步的 DOM 双联表

### 2.1 `step_XXX.llm.txt` —— LLM 视角的简化伪 HTML
```
[58]<a />
    [60]<img alt=Yanxi />
<svg /> <!-- SVG content collapsed -->
|SHADOW(open)|[1]<input placeholder=用户名 id=username name=account />
|SHADOW(open)|[3]<input placeholder=密码 type=password />
|SHADOW(open)|[4]<input placeholder=验证码 id=code name=code type=text />
[9]<img />
[7]<button type=submit />
    登 录
```
**注意几个关键设计**：
- `[index]` —— 框架自动生成的交互索引，LLM 只能用这些 index 来 click/input
- `|SHADOW(open)|` —— 标注这是 shadow DOM 里的元素（用户名/密码/验证码输入框都是 shadow DOM，所以常规 Playwright 脚本很容易踩坑，但 browser-use 已处理）
- `<svg /> <!-- collapsed -->` —— 自动折叠无语义大块内容
- `|scroll element|<div />` —— 可滚动容器标记（步骤 20 可见）
- 文本内容直接 inline（"登 录"、"记住密码"）
- **整份 DOM 只有 ~600 字节**，比原始 HTML 小 1-2 个数量级，这是 browser-use 「能让 LLM 理解大型页面」的核心技巧

**本次跑批的 DOM 体积演化很说明问题**：

| step | url | DOM 大小 | 状态 |
|---|---|---|---|
| 1-9 | `/signin` | 577-627 B | 登录页，交互元素 ~10 个 |
| 10  | `/6/app`  | **24 B**（只有"加载中，请稍后..."）| 登录成功但 SPA 还在加载 |
| 11-16 | `/6/app` | 283 B | 顶部 header 出来了，但左侧导航没出 |
| 17  | `/6/app`  | **24 B** | 刷新页面后又回到 loading |
| 18-26 | `/6/app` | 287-327 B | 又出 header，导航始终没出 |

→ **DOM 大小本身就是很好的「页面状态指纹」**，可以用它做 loading 检测、页面跳转检测。

### 2.2 `step_XXX.selector_map.json` —— index 到原生元素的映射
```jsonc
{
  "1": {
    "tag": "INPUT",
    "xpath": "html/body/div/div[2]/div/div[2]/form/div/div[1]/input",
    "attributes": { "placeholder": "用户名", "id": "username", "name": "account", "value": "" },
    "ax_name": ""
  },
  "7": {
    "tag": "BUTTON",
    "xpath": "html/body/div/div[2]/div/div[2]/form/div/div[6]/button",
    "attributes": { "type": "submit", "class": "ant-btn ant-btn-lg" },
    "ax_name": "登 录"
  },
  "9": {
    "tag": "IMG",
    "xpath": ".../div[3]/div[2]/img",
    "attributes": { "src": "/login/verifyCode?r=0.7654712025661949" }
  },
  "60": {
    "tag": "IMG",
    "attributes": { "src": "data:image/png;base64,..." /* 12KB 内联图 */ }
  }
}
```
**这是把 LLM 的语义动作落地成 Playwright/Selenium 脚本的 Rosetta Stone**：
- `[index]` 是 LLM 的抽象句柄 → `xpath` / `id` / `name` / `ax_name` 任一项都能写成稳定 selector
- `attributes` 里甚至有**验证码图片的真实 URL**（`/login/verifyCode?r=...`），直接可以 fetch 后喂给 OCR
- `ax_name`（accessibility 名）"登 录" 比 xpath 稳定得多，是跨版本复用的首选
- 注意 index 数字不是稳定 key（**每步重新计算**），要想跨步追踪同一元素，要用 `history.json` 里的 `stable_hash`（见 §4）

---

## 3. `summary.json` —— 全局概览

```jsonc
{
  "num_steps": 27,
  "duration_seconds": 570.78,
  "is_done": true,
  "is_successful": false,
  "final_result": "### 任务完成情况报告\n1. ✅ 登录步骤已成功完成...\n2. ❌ 无法进入外呼工作台...",
  "urls":          [ 10×/signin, 17×/6/app ],
  "action_names":  [ "navigate","input","input","wait","wait","wait","wait","click","wait","input","click","click","wait","input","click","wait",...,"done" ],
  "errors":        [ null × 27 ],
  "extracted_content": [ "🔗 Navigated to .../signin", "Typed 'agentClaw'", "Typed 'Aa123456'", "Waited 3s", ..., "Typed '7556'", "Clicked button \"登 录\"", "Typed '3'", ..., "done" ],
  "action_history": [[...]]
}
```

从 `extracted_content` 可以像看流水账一样读出整个探索过程：

```
step 1:  Navigated to /signin
step 2:  Typed 'agentClaw' → Typed 'Aa123456'
step 3-6: 4 次 wait 等页面加载
step 7:  Clicked img    ← 点击验证码图片（猜它要刷新）
step 8:  Typed '7556'   ← 第一次尝试（OCR 字符，错）
step 9:  Clicked 登录 → 失败
step 10: Clicked img    ← 刷新
step 11-12: Typed '3' → Clicked 登录（解出 6-3=3，成功！）
step 13-18: 登录后持续 wait，页面没加载出来
step 22: evaluate       ← LLM 写了段 JS 尝试主动触发
step 26: scroll × 3、click 展开左侧栏 ← 自救失败
step 27: done(success=false)
```

**`action_history`（更详尽的版本，含每步 `interacted_element` 的 xpath）** 是最适合下游做「轨迹挖掘」的字段。

---

## 4. `history.json` —— 权威原始数据（314 KB）

官方 `AgentHistoryList.save_to_file()` 的产物，结构是：

```jsonc
{
  "history": [
    {
      "model_output": { ... /* §1.2+1.3 + plan_update + current_plan_item */ },
      "result": [
        {
          "is_done": false,
          "long_term_memory": "Typed 'agentClaw'",
          "extracted_content": "Typed 'agentClaw'",
          "metadata": { "input_x": 965.68, "input_y": 24.49 }  // 动作的实际像素坐标！
        },
        ...
      ],
      "state": {
        "tabs": [...],
        "screenshot_path": "C:\\Users\\...\\screenshots\\step_1.png",
        "interacted_element": [
          {
            "node_id": 136,
            "backend_node_id": 1,
            "node_type": 1,
            "node_name": "INPUT",
            "attributes": { "placeholder": "用户名", "id": "username", ... },
            "x_path": "html/body/div/div[2]/div/div[2]/form/div/div[1]/input",
            "element_hash": 423132410057882466,
            "stable_hash": 11952347456126352221,   // ★ 跨步稳定 hash
            "bounds": { "x": 855, "y": -50.97, "width": 221.23, "height": 33.99 },
            "ax_name": null
          },
          { /* 第二个 action 对应的元素 */ }
        ],
        "url": "https://yxka-open.jd.com/signin",
        "title": "yxka-open.jd.com/signin"
      },
      "metadata": {
        "step_start_time": 1776996159.52,
        "step_end_time":   1776996180.55,
        "step_number": 1,
        "step_interval": 0.0
      },
      "state_message": "<agent_history>...<browser_state>...简化 DOM...</browser_state>..."
    },
    ...
  ]
}
```

对比本目录其他文件，`history.json` 多出的独家信息：

| 字段 | 说明 |
|---|---|
| `result[i].metadata.input_x / input_y` | **动作的实际像素点**（鼠标落点），可重放操作 |
| `state.interacted_element[i]` | 每个 action **真正操作到的那个元素**（xpath + bounds + stable_hash），比 `selector_map` 更精准（后者是"候选 pool"）|
| `stable_hash` | 动态 class 已过滤的稳定哈希，**跨步追同一元素**用它 |
| `bounds` | 元素屏幕坐标盒子，可直接用于视觉验证 / 标注 |
| `metadata.step_start_time / step_end_time` | Unix 时间戳，可计算每步耗时、画甘特图 |
| `state_message` | **喂给 LLM 的完整 prompt 片段**，含系统拼装的 `<browser_state>` + `<agent_history>` + `<agent_state>` —— 复现或 debug 必备 |

---

## 5. `screenshot_paths.json` —— 截图清单

```
[
  null,  // 第 0 步（init navigate）无截图
  "C:\\Users\\LIUGUO~1.3\\AppData\\Local\\Temp\\browser_use_agent_<uuid>\\screenshots\\step_1.png",
  ...26 张
]
```
- 路径是 **系统 TEMP 目录**（browser-use 默认），不在 `artifacts/screenshots/` 里
- 想固定保存，改 `BrowserProfile(screenshots_path=...)` 或者在回调里 `shutil.copy` 一下
- 每张图大约 1280×720 PNG，对应当步 `state_message` 里喂给 LLM 的视觉输入

---

## 6. 这些数据能做什么（实战清单）

1. **生成 Playwright 脚本**：把 `history.json` 每步的 `interacted_element.x_path` + `action` 拼接成 `page.locator(xpath).click()` / `.fill()`，跳过 LLM 直接跑。browser-use 源码里有个被注释的 `save_as_playwright_script` 就是干这个的，你可以照着实现。
2. **错误恢复模式挖掘**：过滤 `evaluation_previous_goal` 里含 `Failure` 的步骤，看 `thinking` 怎么纠错（本次例子：step 8 OCR 错字符→ step 10 主动点刷新→step 11 改算数学，是很棒的纠错链路）。
3. **页面状态指纹库**：用 `dom/step_XXX.llm.txt` 的 MD5 或 DOM 大小，做"是否到达已知页面"判断。loading 态 24B / header 态 283B / 正常态 600B+ 很分明。
4. **稳定选择器挖掘**：用 `stable_hash` 聚合多次跑批的 `interacted_element`，对同一逻辑元素的 xpath / ax_name / id 取交集，得到"最抗变化的选择器"。
5. **动作轨迹可视化**：`metadata.input_x/y` + `bounds` + `screenshot_path` → 画出「鼠标轨迹 + 截图」的回放动画，直接看 Agent 在屏幕上做了什么。
6. **业务子任务聚类**：`next_goal` 文本做 embedding，聚出"登录"/"识别验证码"/"寻找导航项"等业务簇，用于训 reward 模型。
7. **失败根因分析**：本次 `is_successful=false` 就是现成案例 —— LLM 尝试了 wait→refresh→evaluate→scroll→click 共 5 种自救手段都没能让 SPA 加载出来，说明这个 JD 平台 post-login 页对无头/受控浏览器有专门的反爬检测，下一步可以在 `BrowserSession` 里注入反检测脚本再跑。