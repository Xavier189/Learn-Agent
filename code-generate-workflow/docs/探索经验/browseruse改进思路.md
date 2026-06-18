# Browser-Use 工作区经验总结

## 1. 工作区概览

本项目基于 [browser-use](https://github.com/browser-use/browser-use) 库进行浏览器自动化测试与源码分析。

### 目录结构
- `browser-use/` — browser-use 源码（本地修改版）
- `test_src/` — 测试脚本（3个迭代版本）
- `venv/` — Python 3.11 虚拟环境

### 测试脚本演进
| 版本 | 文件 | 用途 |
|------|------|------|
| v1 | `test_src/test_baidu_agent.py` | 基础截图流程验证 |
| v2 | `test_src/test_baidu_screenshot_v5.py` | 索引稳定性初步测试 |
| v3 | `test_src/test_index_consistency.py` | 完整的一致性验证方案（最成熟） |

---

## 2. Agent 核心循环机制

### 主循环流程
```
step() → _prepare_context() → _get_next_action() → _execute_actions() → _post_process()
```

### 每步 LLM 输入构建（`prompts.py`）
```
<agent_history>   ← 历史操作记录（evaluation + action_results）
<agent_state>     ← memory 字段 + 当前目标
<browser_state>   ← DOM 树 + 可交互元素索引 + 截图
<read_state>      ← 读取到的文本内容（如有）
```

### 关键数据流
```
AgentOutput
  ├── evaluation_previous_goal  ← 上一步评估
  ├── memory                    ← 跨步记忆（LLM 自维护）
  └── next_goal                 ← 下一步目标

ActionResult
  ├── long_term_memory     ← 压缩后保留的记忆
  ├── extracted_content    ← 操作结果描述
  └── error                ← 错误信息
```

### 历史记录写入优先级（`message_manager/service.py:301-386`）
1. `long_term_memory`（最高优先）
2. `extracted_content`（次优先）
3. `error`（始终追加）

### 历史压缩机制
- 每 25 步或超 40k 字符触发 `MessageCompaction`
- 压缩时 `long_term_memory` 保留，`extracted_content` 丢弃

---

## 3. 元素索引一致性

### 已验证结论
- **同一页面不刷新**：编号 100% 一致
- **刷新后**：`backend_node_id` 可能变化（Chrome 内部分配机制）
- **同一元素刷新后**：新编号仍指向同一内容，但数值可能不同

### 索引本质
- `backend_node_id` 是 Chrome CDP 分配的内部 ID
- 页面结构变化（JS 动态修改/刷新）会导致重新分配
- browser-use 用 `backend_node_id` 作为元素索引传给 LLM

---

## 4. 历史记录信息不对称问题（核心发现）

### 问题描述
click 成功和失败时记录的信息不对称，导致 LLM 重试时缺乏有效参考：

| 场景 | 当前记录 | 缺失信息 |
|------|----------|----------|
| click 成功 | `Clicked button "提交"` | 无 index、无位置、无颜色 |
| click 失败 | `Failed to click element <button index=33>` | 有 index 但刷新后失效、无视觉描述 |
| input 成功 | `Typed 'hello'` | 连目标元素都没记 |

### 根因
- `get_click_description()`（`tools/utils.py`）只提取标签名+文本+少量属性
- 未利用 `EnhancedDOMTreeNode` 上的位置、颜色等丰富信息
- LLM 避免重复错误完全依赖自己的 `memory` 字段，而非结构化的历史记录

---

## 5. 失败时加入视觉描述的可行性分析

### 数据可用性（✅ 完全可行）

`EnhancedSnapshotNode`（`dom/views.py:324`）已有丰富数据：

| 数据 | 字段 | 可推导的视觉描述 |
|------|------|------------------|
| 位置 | `bounds: DOMRect` (x,y,width,height) | "左侧/右侧/顶部/底部" |
| 颜色 | `computed_styles['background-color']` | "绿色/红色/蓝色" |
| 透明度 | `computed_styles['opacity']` | "半透明" |
| 光标 | `cursor_style` | "手型光标" |
| 可见性 | `is_visible` | "不可见" |

**关键发现**：`REQUIRED_COMPUTED_STYLES`（`dom/enhanced_snapshot.py:17`）已包含 `background-color`，无需额外 CDP 请求。

### 位置描述生成
```
bounds.x < viewport_width/3  → "左侧"
bounds.x > viewport_width*2/3 → "右侧"
bounds.y < viewport_height/3 → "顶部"
bounds.y > viewport_height*2/3 → "底部"
```

### 颜色描述生成
- `background-color` 为 CSS 计算值如 `rgba(76, 175, 80, 1)`
- 需 RGB → 色相分类映射（红/绿/蓝/黄/灰/白/黑）
- 限制：仅背景色，不含文字颜色（`color` 未在 REQUIRED_COMPUTED_STYLES 中）
- 很多按钮的"颜色"来自 border/gradient/图标，`background-color` 可能不够

### 刷新后参考价值
- index 刷新后失效，但视觉描述（"左边的绿色按钮"）相对稳定
- LLM 可结合新截图 + 描述定位相似元素
- 语义描述比 `index=33` 更有指导意义

### 改动范围（仅 2 处）

**A. 成功时**：改 `get_click_description()`（`tools/utils.py`）加入方位+颜色
**B. 失败时**：改 `default_action_watchdog.py:1043` 的 `element_info` 加入方位+颜色

### Token 开销
- 当前：`Failed to click element <button index=33>` ≈ 8 tokens
- 改后：`Failed to click element <button index=33 pos=left color=green "提交">` ≈ 15 tokens
- 25步后约多 175 tokens，可忽略

### 建议实现策略
1. 新增 `get_visual_description(node, viewport)` 工具函数
2. 成功/失败时都附加视觉描述
3. 颜色映射用简单 RGB→色相分类

---

## 6. 关键源码索引

| 模块 | 文件 | 关键内容 |
|------|------|----------|
| Agent 主循环 | `agent/service.py` | step(), _get_next_action(), _execute_actions() |
| 消息管理 | `agent/message_manager/service.py` | 历史记录写入逻辑 |
| 历史数据结构 | `agent/message_manager/views.py` | HistoryItem, MessageManagerState |
| LLM 输入构建 | `agent/prompts.py` | agent_history + browser_state + screenshot |
| Agent 输出 | `agent/views.py` | AgentOutput, AgentBrain, ActionResult |
| 系统提示 | `agent/system_prompts/system_prompt.md` | LLM 行为规范 |
| 动作执行 | `tools/service.py` | click/input 等的 ActionResult 生成 |
| 描述生成 | `tools/utils.py` | get_click_description() |
| 失败处理 | `browser/watchdogs/default_action_watchdog.py` | BrowserError 构造 |
| DOM 节点 | `dom/views.py` | EnhancedDOMTreeNode, EnhancedSnapshotNode, DOMRect |
| 快照处理 | `dom/enhanced_snapshot.py` | REQUIRED_COMPUTED_STYLES, computed_styles 解析 |
| 截图标注 | `browser/python_highlights.py` | 元素高亮标注系统 |