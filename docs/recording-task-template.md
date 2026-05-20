# Explorer 录制任务模板

把你想要 Explorer Agent 录制的业务流程，按下面 7 段填进 sidepanel 的输入框。Agent 会把这份模板当作"剧本"执行，每点一次就 `annotate_atom`，每段流程结束就 `end_macro`，最终产出一份 ToolSet Manifest。

适用范围：CRM、ERP、报销、审批、AB 后台 —— 任何 SPA 业务系统。

---

## 模板（复制 ↓ 这一段，填空后粘到 sidepanel）

```markdown
## 系统
- 名称：<平台名>
- 入口 URL：<主入口完整 URL>
- 你需要先做：<已登录 / 我会代登 / 你自己登 - 三选一>

## 录制目标
本次要覆盖的业务范围：<一句话>

期望产出的 macro 列表（不填则由你自主拆分）：
- <macro_name_1>: <一句话>
- <macro_name_2>: <一句话>

## 流程
按顺序执行：
1. <步骤 1>
2. <步骤 2>
3. <步骤 3>

异常分支：
- 如果 <X 情况>：<怎么处理>

## 已验证的页面元素（可选，留空就靠 agent 自己找）
- <元素名>：<xpath / css / 文本锚点>
- <元素名>：<xpath / css / 文本锚点>

## 业务状态（可选）
建议使用：<state_a>, <state_b>, <state_c>
状态变迁：<state_a> → <state_b> → <state_c>

## 安全约束（强烈建议填，不然 agent 默认会真执行）
✅ 可以真执行：
- <如：登录、点菜单、查看详情>

⚠️ 仅录制 locator，不要真执行：
- <如：提交、删除、发送>
- 遇到这类动作：annotate_atom + snapshot_state 后调用 ask_user 让我确认

🧪 测试数据：
- <测试账号 / 测试对象>

## 完成标准
当 <X 条件> 时，调用 done 工具结束录制。
建议步数预算：<N> 步，超出请提前 done 并报告进度。
```

---

## 每段的作用与填写要点

| 段 | 作用 | 不填的代价 |
|---|---|---|
| **系统** | 让 agent 知道当前在哪、是否已具备登录态 | agent 可能从首页瞎点起，浪费步数 |
| **录制目标** | 切到"录制能力"模式，预设 macro 名 | agent 自己起名，可能录成一个超长 macro |
| **流程** | Agent 的"剧本"，业务步骤粒度即可 | agent 漫游探索，状态机驱动业务容易跑偏 |
| **已验证元素** | 当 ARIA 缺失、文本含特殊字符时直接给答案 | agent 自己摸，多花 token，可能卡住 |
| **业务状态** | 统一 `snapshot_state` 用的状态名 | 状态名分散（一会 calling 一会 in_call） |
| **安全约束** | 阻止 agent 真发拨号、真提交、真删除 | 可能污染数据/打扰真用户。**永远填这段** |
| **完成标准** | 探索模式没有天然终点，必须明确停止条件 | agent 跑到 maxSteps 才停，录冗余 macro |

---

## 填写小技巧

1. **一次只录一个业务流程**。比如 CRM 里"外呼"和"客户管理"是两个独立流程，别塞一份模板里。
2. **macro 名用业务动词**：`dial_customer`、`submit_order`、`archive_ticket` —— 不要 `step_1`、`do_thing`。
3. **状态名用 snake_case**：`detail_loaded`、`postcall_saved`，写在 manifest 里就一致了。
4. **"已验证元素"段哪怕只填一两个最关键的**，对 agent 帮助也很大 —— 一个准确 xpath 比 5 行猜测描述强。
5. **安全约束里的"⚠️"清单要具体**：写"提交按钮"不如写"客户详情页的'保存并下一条'按钮"。Agent 会按字面理解。

---

## 真实例子

见 [recording-task-example-crm.md](./recording-task-example-crm.md) —— 填好的京东外呼 CRM 录制任务，可以直接对照参考。

---

## 这份模板和系统的关系

```
EXPLORER_SYSTEM_PROMPT (扩展内置)
   ↓ 告诉 agent："你在录制模式，每个动作要 annotate"
   ↓
你的任务模板 (本文档)
   ↓ 告诉 agent："录什么、边界在哪、何时停"
   ↓
Agent 边操作页面边录制 → 你点 ⬇ 下载 manifest
```

不需要改代码，把模板填好粘进 sidepanel 就行。

---

## Roadmap

这是第一版的"裸文本模板"。当你录过 3-5 个不同业务后，可以考虑升级：

- **结构化表单**：sidepanel 里给每段一个输入框，避免漏填
- **代码层 guard**：把"安全约束"做成运行时检测，工具 execute 里识别危险关键词后强制 ask_user
- **预置 locator 注入**：录制开始前把"已验证元素"喂给 explorer 的 `interactiveWhitelist`，省去 agent 找元素的步数
