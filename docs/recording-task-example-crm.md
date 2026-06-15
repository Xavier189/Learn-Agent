# 录制任务示例：京东外呼 CRM

这是一份**填好的**录制任务模板，对应 [docs/business-workflow.md](./business-workflow.md) 里的外呼业务。

下面 ↓ 这一段（从 `## 系统` 开始）就是你直接粘到 Explorer sidepanel 输入框的内容。

---

## 可粘贴的任务

```markdown
## 系统
- 名称：京东营销开放平台·外呼坐席工作台
- 入口 URL：https://yxka-open.jd.com/6/app/interactive-marketing/2352/outbound-call/workbench
- 你需要先做：我已登录，直接进入工作台

## 录制目标
覆盖坐席从"置忙"到"话后保存"的完整闭环。

期望产出的 macro：
- pick_task_and_load_customer: 在工作台选一个任务并加载客户详情
- locate_dial_button: 找到客户详情页的拨号按钮并成功拨打电话
- fill_postcall_form: 在话后表单填写任务进展、服务标签、沟通小结
- save_and_next: 点击保存并切换到下一条

## 流程
按顺序执行：
1. 等待坐席状态变成"置忙"（系统自动）→ 调用 snapshot_state("busy")
2. 点击"客户详情"区域
3. 点击任务下拉
4. 在下拉里选择真实 option
5. 点击"确 定"按钮（注意：文本中间有空格）
6. 页面加载客户详情和话后表单 → snapshot_state("detail_loaded")
   - 如果显示"当前未发现新任务"，则说明没有可拨打的用户，换下一个任务
7. 在客户详情页找到拨号按钮，并点击拨号按钮。
   - 拨号按钮点击并拨打成功的标志：会由 “置忙“状态，变为“状态“状态。等待被挂断后，会变为“话后“状态
8. 在话后表单依次填写：任务进展、服务标签、沟通小结
   - 如果遇到下拉，可以选择任意有效 option 用于录制
9. 找到并点击 "保存"。 保存成功，或任务遍历尽都没有找到可拨打任务，则整体流程成功结束。

异常分支：
- 在客户详情区域显示'当前未发现新任务'，任务下拉框为空，无法选择任务加载客户详情。则切换到下一个任务进行尝试看有没有可拨打的用户，如果任务耗尽，则报告任务无可拨打的用户。 
- 拨号按钮：是一个 <img>，没有标准交互属性，但点击它会发起拨号，与挂断按钮可能造成混淆，如果反复点击仍不符合预期，可以暂停并询问用户）

## 业务状态
使用 snake_case，按变迁顺序：
- offline       — 坐席离线（页面初始）
- busy          — 已置忙（系统自动登录后）
- detail_pending — 进入客户详情区域，等待选任务
- detail_loaded — 已选任务并加载客户详情
- dial_ready    — 已找到拨号按钮，准备拨号
- calling       — 通话中（实际录制时不会进入此状态）
- postcall      — 话后阶段，表单可填
- postcall_saved — 已保存（实际录制时不会进入此状态）
- no_more_tasks — 当前任务名单耗尽

变迁主路径：offline → busy → detail_pending → detail_loaded → dial_ready → (calling) → postcall → (postcall_saved)

## 安全约束
✅ 可以真执行：
- 等待状态变化（不点任何东西）
- 点客户详情区域
- 点任务下拉、选 option、点"确 定"
- 在话后表单的输入框里写入测试文字、选择下拉 option

⚠️ 仅录制 locator，不要真执行：
- **拨号按钮**（会真打给客户！）
  → 找到它后调用 annotate_atom 记录名字+描述+locator
  → 然后 snapshot_state("dial_ready")
  → 然后 end_macro 关闭 locate_dial_button
  → 绝对不要调用 click_element_by_index 真点它
- **"保存"或"保存，下一条"按钮**（会真提交记录到生产）
  → 同上，annotate 后调用 ask_user 询问是否继续

🧪 测试数据：
- 测试任务名：yang_test_05
- 话后表单的测试输入：可以用"录制测试"几个字

## 完成标准
当下面 5 个 macro 都已被 begin/end 后，调用 done：
1. pick_task_and_load_customer
2. locate_dial_button
3. fill_postcall_form
4. save_and_next
5. try_next_task


步数预算：30 步。如果超过，提前调用 done 并报告：
- 已成功录制的 macro 列表
- 卡住的步骤（哪一段没完成、原因）
- 任何观察到但未录制的可疑元素（供下一轮录制补）
```

---

## 这份模板覆盖到了哪些设计要点

| 设计要点 | 体现位置 |
|---|---|
| 业务目标边界明确 | "录制目标"段限定 4 个 macro，不是模糊的"完成业务" |
| 流程支持分支 | "异常分支"段处理"无任务""验证码""字段缺失" |
| Locator 预填省试错 | "已验证的页面元素"给了拨号 xpath 和"确 定"按钮的文本特征 |
| 状态命名规范 | "业务状态"段一次性给出 9 个 snake_case 状态 + 变迁图 |
| 真假动作分离 | "安全约束"明确哪些可以真做、哪些只录 locator，并给出具体处理步骤 |
| 终止条件清晰 | "完成标准"用 4 个 macro 完成度作为停止信号 + 步数兜底 |

---

## 一些刻意留白的地方

我**没在模板里写**这些东西，理由如下：

- **登录流程**：业务流程文档里有，但 sidepanel 里粘明文密码不安全。要录登录就单独写一份"登录专项"模板，且别用真账号。
- **验证码识别**：当前 PageAgent 不支持视觉，验证码必须人工。模板里没让 agent 自己尝试 OCR。
- **完整状态机的所有变迁路径**：只给了主路径。`no_more_tasks` 这种支路不画箭头，留给 agent 在异常分支里自然触发。
- **录制 calling 和 postcall_saved 状态**：这两个状态需要真发起呼叫/真保存才会出现，模板里明确说"实际录制时不会进入"，避免 agent 想去触发。
