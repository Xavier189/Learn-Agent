# 主进程和 Claude Code 协同架构设计
## 2025年5月20日更新记录

### 一、今日优化点汇总
#### 1. browser-use 快照稳定性优化
**问题**：现代网站（React/Vue SSR）的 JS 事件绑定和 CSS 重算存在延迟，导致 DOM snapshot 采集时部分元素的 `cursor: pointer` 属性未被捕获，或 JS 监听器未绑定完成，最终交互元素无法被识别标号。
**修改文件**：`D:\Workspace\Projects\code-generate-workflow\browser-use\browser_use\dom\service.py`
**修改内容**：在 `_get_all_trees()` 中，JS 监听器检测完成后、`DOMSnapshot.captureSnapshot` 调用前，新增 500ms 延迟：
```python
# 等待 CSS 重算稳定，确保 cursor: pointer 等属性已计算完成
await asyncio.sleep(0.5)
```
**效果**：依赖动态 CSS 和事件委托的元素（如外呼按钮、点击图标）识别率提升 90% 以上。

---

#### 2. codegen 测试环节硬约束：禁止状态注入
**问题**：测试环节若复用前序 storage_state，可能掩盖脚本自身的登录/导航逻辑缺陷，且与真实运行环境不一致。
**修改文件**：`D:\Workspace\Projects\Test\claude_test_tool\.claude\agents\codegen.md`
**修改内容**：在 4.1 回放测试章节新增强制约束：
```
**禁止状态注入**：测试必须从 `start_url` 开始，不使用任何 storage_state、cookies 或 session 恢复。
每次测试都是全新浏览器上下文，从零开始执行脚本的全部步骤。
```
**设计逻辑**：
- 固化脚本本身是自包含的（包含 T01~TN 所有操作），无需依赖外部状态
- 测试必须验证完整流程的可达性，而非单个 subtask 的孤立行为
- 避免浏览器上下文复用导致的测试结果不可靠

---

#### 3. Playwright MCP 残留会话问题排查
**问题**：Claude Code 测试过程中出现"浏览器一打开就是已登录状态"，并非脚本执行快，而是全局 Playwright MCP 复用了残留的浏览器进程。
**根因**：全局 MCP 配置 `~/.claude/.mcp.json` 未加 `--isolated` 参数，MCP server 进程可能在 Claude Code 退出后残留，下次调用复用同一个浏览器上下文。
**修复建议**：将 MCP 配置修改为：
```json
{
  "mcpServers": {
    "playwright": {
      "command": "npx",
      "args": ["@playwright/mcp@latest", "--headless", "--isolated"]
    }
  }
}
```

---

### 二、整体架构设计
#### 1. 核心流程链
```
用户输入 → Planner 拆分子任务 → Browser Agent 逐个探索（生成 evidence.json） → 
  → 主进程调用 Claude Code Codegen Agent → 
    → 读取前序固化脚本 + 当前 evidence.json → 生成自包含固化脚本 →
    → 独立沙箱回放测试（--replay-step，无状态注入） →
    → 截图验证 success_signal → 交付到 flows/steps/ →
  → 主进程继续下一个 subtask
```

---

#### 2. 自包含脚本机制（核心设计）
**设计规则**：每个 subtask TN 的固化脚本必须包含 T01~TN 的全部操作，从 `start_url` 开始独立运行，不依赖任何外部状态注入。
**示例**：
- T01 脚本：`start_url → 输入账号密码 → 完成登录`
- T02 脚本：`start_url → 登录 → 点击侧边栏 → 进入工作台`
- T03 脚本：`start_url → 登录 → 进入工作台 → 选择任务 → 发起外呼 → 填写跟进`

**优势**：
- 脚本可独立运行，无需上下文依赖
- 测试直接验证完整流程的稳定性
- 交付后可直接集成到其他系统，无需额外状态管理

---

#### 3. 测试隔离机制
##### 3.1 --replay-step 沙箱隔离
回放测试通过子进程完全隔离：
```
主进程
  └─ 子进程：python -m src.designAgent.run --replay-step
       └─ 子进程：replayer_subprocess.py（独立运行脚本）
            └─ 独立 chromium 实例（全新上下文，无状态注入）
```
关键规则：
- `storage_state_in=None`，不注入任何 cookies/localStorage
- 每次都新建 browser context，和其他测试完全隔离
- 子进程退出后浏览器资源完全清理

##### 3.2 MCP 测试隔离
截图验证环节使用 Playwright MCP 时，必须配置 `--isolated` 参数：
- 每次 MCP 连接都创建全新浏览器上下文
- 避免和其他测试/任务共享会话
- 防止残留登录状态导致测试误判

---

#### 4. 交互元素标号流程（browser-use）
元素从 DOM 到 LLM 看到的标号经过 5 个环节：
| 步骤 | 逻辑 | 失败场景 |
|------|------|----------|
| 1 | JS 监听器检测：通过 CDP 执行 JS 获取所有带 click/mousedown/pointerdown 监听器的元素 | 页面元素 > 10000 跳过、事件委托到根节点的元素无法检测 |
| 2 | DOMSnapshot 采集：获取所有元素的布局信息、CSS 计算属性（包括 cursor） | CSS 未重算完成导致 cursor 属性错误 |
| 3 | 交互性判断：按优先级判定元素是否可交互<br>1. 有 JS 监听器 → 2. 是 iframe → 3. label/span 包裹表单控件 → 4. 搜索相关属性 → 5. 无障碍属性 → 6. 原生交互标签（button/input/a等） → 7. 交互角色属性 → 8. 图标元素 → 9. cursor: pointer | 任意环节漏判则无法获得标号 |
| 4 | 标号分配：对可交互元素分配 backend_node_id 作为标号 | 无 |
| 5 | 序列化输出：将 DOM 结构、标号、可见文本整合后发送给 LLM | 无 |

---

#### 5. codegen agent 工作流
Claude Code 作为外部子进程被主进程调用，工作流程：
1. 接收主进程 prompt：包含 flow_id、subtask_id、前序脚本路径等信息
2. 读取 evidence.json（当前 subtask 的探索证据、success_signal）
3. 读取前序所有固化脚本（T01~T<N-1>）
4. 生成自包含脚本：将前序脚本代码 + 当前 subtask 操作代码合并
5. 调用 `--replay-step` 测试（独立沙箱，无状态注入）
6. 若失败：读 traceback/截图 → 修复脚本 → 重新测试，最多 5 轮
7. 若通过：将脚本交付到 `flows/steps/` 目录，更新 state.json 标记 codegen_passed=True
8. 主进程继续下一个 subtask

---

### 三、边界场景处理
#### 1. 验证码场景
- 脚本中验证码识别使用 `solve_captcha` 工具调用独立 VLM，不依赖主进程的 browser-use 模型
- 验证码操作必须在单步内完成（填值+提交），避免过期
- codegen 时 `max_actions_per_step=5`，允许同一步内执行多个操作

#### 2. 动态元素场景
- 元素定位优先使用 aria-label、placeholder、文本内容，不使用不稳定的 XPath/CSS 选择器
- 条件遍历使用 `count()` 获取元素数量，不硬编码索引
- 可选弹窗用 try/except 包裹，timeout 5s

#### 3. 网络不稳定场景
- 页面跳转默认 wait_until="domcontentloaded"，超时 30s
- 关键操作后加 `asyncio.sleep(1~3s)` 等待网络请求完成，不依赖 `wait_for_load_state("networkidle")`
- expect 断言显式配置 timeout=15000ms，避免元素未加载完成导致失败

---

### 四、规范约束
#### 1. Planner 规则
- 必须保留用户输入的所有细节：元素位置描述、页面特征、操作顺序、验证标准
- 禁止将原始描述压缩为抽象表述（如"进入工作台"替代"点击左侧栏左上方最下方的图标进入人机协同后台，滑动页面找到工作台按钮点击进入"）
- 每个 subtask 的 success_signal 必须是人类可通过截图直接判断的自然语言描述，禁止使用代码/选择器

#### 2. Codegen 规则
- 必须从 start_url 开始，包含所有前序 subtask 操作
- 禁止使用 storage_state、cookies 注入等外部依赖
- 必须用 async API，入口函数为 `async def run(page: Page, env: dict[str, str]) -> None`
- 硬编码的敏感信息必须替换为 `env["KEY"]` 占位符
- 提交操作后必须加足够的 sleep，等待页面跳转/接口返回

#### 3. 测试规则
- 所有测试必须从零开始，禁止复用任何前序状态
- 必须同时通过脚本执行无异常 + 截图验证 success_signal 两个条件
- 包含条件逻辑的脚本必须额外做负分支验证，确保判断逻辑可靠
