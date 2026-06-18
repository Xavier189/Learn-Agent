# 经验总结：codegen strict mode 消歧与 faulthandler 诊断

## 日期
2026-04-30

## 背景

T02 codegen 回放反复失败，核心报错：
```
Error: Locator.scroll_into_view_if_needed: Error: strict mode violation: get_by_text("工作台") resolved to 2 elements
```

浏览器自动探索阶段 T02 通过（status=passed），但 LLM 合成的 Playwright 脚本回放时因 strict mode violation 崩溃。同时进程超时后 faulthandler dump 输出大量无关线程堆栈，干扰问题定位。

## 问题一：strict mode violation

### 根因

LLM 合成脚本时，对页面上可能出现多个同名的中文短文本（如"工作台"、"客户详情"、"外呼电话"），直接使用 `get_by_text()` 或 `get_by_role(name=...)` 作为唯一 locator，触发 Playwright strict mode（要求精确匹配 1 个元素）。

### 具体案例

T02 目标页面（言犀工作台）中，"工作台"一词同时出现在：
1. 左侧导航菜单的链接文本（`<a href=".../workbench">工作台</a>`）
2. 页面顶部 tab 栏的 tab 标签

LLM 生成的代码：
```python
# ❌ 命中 2 个元素
await page.get_by_text("工作台").click()
```

正确做法：
```python
# ✅ 用 evidence 提供的 xpath 精确定位
await page.locator('xpath=/html/body/div[1]/section/main/div/div/div[1]/div[2]/div/div[2]/ul/li[4]/ul/li[1]/a').click()

# ✅ 或组合属性消歧
await page.get_by_role("link", name="工作台").and_(page.locator('[href*="workbench"]')).click()
```

### 验证断言也有同样问题

```python
# ❌ "客户详情"同样出现多次（导航 + 内容区）
await expect(page.get_by_text("客户详情")).to_be_visible()

# ✅ 用 xpath 或 filter 收窄
await expect(page.locator('xpath=/html/body/.../a')).to_be_visible()
```

### prompt 约束不足分析

当前 `synth_system.md` 第 37-43 行已写了 strict mode 消歧规则，但 LLM 未遵守，原因：

1. **`get_by_text` 未列入 locator 优先级表**：优先级表（第 24-33 行）只列了 6 种 locator，没有 `get_by_text`，但 action 翻译规则第 54 行 `find_text` 却用了它，prompt 自相矛盾
2. **规则是"建议"而非"强制"**：只说"必须预判性消歧"，没有 ❌/✅ 正反对比示例，LLM 对否定示例更敏感
3. **缺少对验证断言的约束**：`expect(page.get_by_text(...))` 同样受 strict mode 约束，但 prompt 完全没提
4. **硬性判断规则缺失**：通用词的判断依赖 LLM 自觉，应改为硬性规则——"凡 ax_name 是中文短词（≤4字）且 evidence 提供了 xpath/href 时，禁止裸用 get_by_role / get_by_text"

### 拟加强方案（待实施）

在 `synth_system.md` 第 37-43 行区域扩展约 15 行：

```markdown
**strict mode 硬性规则**（违反必报错）：

1. 凡 ax_name / 文本是中文短词（≤4字）且 evidence 提供了 xpath 或 href，
   禁止将 get_by_role / get_by_text 作为唯一 locator，必须用 xpath 或组合限定
2. ❌ page.get_by_text("工作台")              ← strict mode violation
   ✅ page.locator('xpath=/html/body/.../a')  ← 用 evidence 的 xpath
   ✅ page.get_by_role("link", name="工作台").and_(page.locator('[href*="workbench"]'))
3. expect() 断言同样受 strict mode 约束，禁止对可能重复的文本裸用 get_by_text
4. 禁止用 .first 绕过（可能点错元素）
```

## 问题二：faulthandler dump 干扰

### 现象

进程超时后输出大量线程堆栈：
```
Timeout (0:02:00)!
Thread 0x00011a38 (most recent call first):
  File "...concurrent/futures/thread.py", line 90 in _worker
Thread 0x00001ab8 ...
  File "...anyio/_backends/_asyncio.py", line 975 in run
Thread 0x000124e8 ...
  File "...posthog/consumer.py", line 65 in run
```

### 根因

`run.py` 第 21、39-48 行启用了 `faulthandler.dump_traceback_later(timeout=120, repeat=True)`，
每 120 秒 dump 所有线程堆栈到 stderr。这些全是空闲守护线程（线程池工作者、anyio 事件循环、posthog 遥测），
与真正的业务 bug 无关，反而干扰定位。

### 处理

已删除 `run.py` 中的 faulthandler 相关代码（`import faulthandler` 和 try 块）。

### 经验

- 卡死诊断应定向到具体协程（如 `asyncio.all_tasks()`），而非全线程 dump
- faulthandler 适合调试 C 扩展崩溃，不适合 asyncio 协程卡死场景

## 涉及文件

| 文件 | 改动 |
|------|------|
| `src/designAgent/run.py` | 删除 faulthandler 相关代码 |
| `src/designAgent/codegen/prompts/synth_system.md` | 待加强 strict mode 硬性规则 |
| `src/designAgent/codegen/locator_resolver.py` | 参考——P1~P6 优先级决议逻辑 |