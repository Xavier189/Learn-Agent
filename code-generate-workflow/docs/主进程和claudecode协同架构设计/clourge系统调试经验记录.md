# 催收系统（clourge）调试经验记录

> 调试时间：2026-05-28 ~ 2026-05-29
> 系统：clourge.jd.com（鲸小助资管平台）
> flow_id：clourge

## 一、验证码识别问题

### 1.1 VLM 返回空值

**现象**：`solve_captcha()` 第一次识别成功，后续重试持续返回空值，脚本陷入死循环。

**根因**：不是 VLM 能力问题，而是验证码元素未加载就截图。截图里没有验证码，VLM 自然返回空。

**关键发现**：该系统的验证码是**动态加载**的——初始登录页只有用户名和密码框，验证码在**点击密码框后才出现**。

**修复**：synth_system.md 登录表单填写规则明确截图时机：
```
点击用户名框→填入→点击密码框→填入→截图识别验证码→填入验证码→点击登录
```
截图必须在点击密码框之后。

### 1.2 page.reload() 导致白费工作

**现象**：脚本填好账号密码验证码后，失败重试时 `page.reload()` 清空所有已填内容。

**根因**：codegen agent 自行加了 `page.reload()` 作为错误恢复手段，evidence 中并没有这个操作。

**规则更新**：synth_system.md 明确禁止 `page.reload()` 和 `page.goto()`，因为会清空已填内容。

**验证码刷新优先级**：
1. 登录失败后：系统自动刷新验证码，无需手动操作
2. 验证码识别失败时：点击验证码图片触发刷新

## 二、元素定位问题

### 2.1 strict mode violation（exact=True）

**现象**：`get_by_role("button", name="登录")` 匹配到"登录"和"京东账号登录"两个按钮，触发 strict mode violation，脚本永远卡在该步骤。

**根因**：`get_by_role` 默认子串匹配，"登录"是"京东账号登录"的子串。

**规则更新**：synth_system.md 关键约束第 1 条——所有 `get_by_role()` / `get_by_text()` 必须加 `exact=True`，没有例外。

### 2.2 SPA 可滚动容器内元素抽搐

**现象**：点击 SPA 动态面板内的元素时，页面反复抽搐。

**根因**：Playwright `click()` 内部调用 `scrollIntoView()`，在 SPA 可滚动容器中触发滚动→重渲染→布局重排→元素跑出视口→再滚动的死循环。

**解决方案**：区分安全区域和危险区域：
- 安全区域（页面顶层、简单 id）→ 普通 `click()`
- 危险区域（SPA 动态面板、tab 切换后新面板）→ `expect().to_be_attached()` + `click(force=True)`

## 三、浏览器状态恢复问题

### 3.1 storage_state 命名不统一

**现象**：T02 无法恢复 T01 的登录态，浏览器重新跳转到登录页。

**根因**：两条代码路径使用不同命名：
- LLM 路径（replay_in_sandbox）：`storage_iter_*.json`
- Claude Code 路径（replay_step_cli）：`storage_step_*.json`

注入代码查找 `storage_iter_1.json`，但实际文件是 `storage_step_1.json`。

**修复**：统一为 `storage_step_*.json`，修改 3 处引用。

### 3.2 sessionStorage 未被捕获

**现象**：storage_state 注入后浏览器仍然跳转到登录页。

**根因**：该系统的登录态（sessionId）存储在 **sessionStorage** 中，而 Playwright 的 `context.storage_state()` 只捕获 cookies 和 localStorage，不捕获 sessionStorage。

**验证方法**：写脚本检查三个存储位置：
- Cookies：14 个，全是追踪 cookie，无 session/auth cookie
- localStorage：浏览器指纹和追踪数据，无 auth token
- sessionStorage：包含 `sessionId`、`authOrg` 等登录凭证

**修复**：
1. `replayer_subprocess.py`：保存时额外用 `page.evaluate()` 捕获 sessionStorage
2. `run.py`：注入时读取 sessionStorage 文件，通过 CDP `Page.addScriptToEvaluateOnNewDocument` 注入

## 四、synth_system.md 规则迭代

本轮对话中对 synth_system.md 的修改汇总：

| 规则 | 修改内容 | 解决的问题 |
|---|---|---|
| 证据信任原则 | evidence 优先级最高，禁止用浏览器二次验证 | Claude Code 打开浏览器验证元素导致错误判断 |
| 登录表单填写规则 | 明确截图时机：点击密码框后截图 | 验证码动态加载，截图太早导致 VLM 返回空 |
| 禁止 reload/goto | 登录重试禁止 page.reload() 和 page.goto() | 清空已填内容，白费前一步工作 |
| 验证码刷新优先级 | 1.系统自动刷新 2.点击图片刷新 | 替代 page.reload() |
| exact=True 强制规则 | 所有 get_by_role/get_by_text 必须加 exact=True | 子串匹配导致 strict mode violation |
| strict mode 冲突处理 | exact=True 提为第一优先级 | 最简单的消歧方式 |

## 五、关键经验

1. **evidence 是唯一可信输入**：browser-use 探索时的元素和操作 100% 存在，codegen 不应自行验证
2. **规则要强制不要建议**："尽量避免"会被 agent 忽略，"禁止"才会被遵循
3. **登录态存储位置需实测**：不同系统存储方式不同，不能假设是 cookie
4. **Playwright storage_state() 有局限**：不捕获 sessionStorage，需要额外处理
5. **命名规范要统一**：两条代码路径演化容易产生不一致，要在发现时立即统一
