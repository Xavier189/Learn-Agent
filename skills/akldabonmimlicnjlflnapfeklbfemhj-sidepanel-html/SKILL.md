---
name: akldabonmimlicnjlflnapfeklbfemhj-sidepanel-html
description: '登录Clourge CRM系统（鲸小助资管平台），导航到预测式任务执行页面，并将坐席状态设置为空闲以接收外呼任务'
version: 0.1.0
sites:
  - { host: akldabonmimlicnjlflnapfeklbfemhj/sidepanel.html, urlContains: clourge.jd.com }
businessDomain: 'CRM外呼坐席作业'
preconditions:
  - '登录页面已加载 (https://clourge.jd.com/#/login)'
  - '拥有有效的CRM系统账号和密码'
expects:
  - '成功登录到企业端-鲸小助资管平台工作台'
  - '已导航到预测式任务执行页面'
  - '坐席状态已设置为空闲'
parameters:
  username:
    type: string
    required: true
    description: 'CRM系统登录用户名'
  password:
    type: string
    required: true
    description: 'CRM系统登录密码'
provenance:
  source: agent-explored
  recordedAt: '2026-06-11T02:54:46.547Z'
  selfVerified: false
---

# CRM外呼坐席登录与任务导航

## When to use
用户要求登录 Clourge CRM 系统（企业端-鲸小助资管平台，入口 https://clourge.jd.com/#/login）并执行外呼坐席相关操作，如导航到预测式任务执行页面、设置坐席状态、或执行外呼任务。

## Steps

### 1. 登录系统
1. 在登录页面的账号输入框中输入用户名（如 `zwtest7`）。
2. 点击密码输入框，输入密码（如 `Cuishou1!`）。
3. 点击"用户协议"复选框进行勾选。
4. 点击"登录"按钮提交表单。
5. 如果出现验证码，使用 `solve_captcha` 工具识别并填写验证码，然后再次点击登录按钮。可能需要重试。
6. 确认登录成功，页面跳转到"企业端-鲸小助资管平台"工作台。

> **宏**: `login_clourge` — 包含登录按钮点击步骤。登录前的输入操作（用户名、密码、勾选协议）需在宏外完成，因为这些是参数化的。

### 2. 导航到预测式任务执行页面
1. 在左侧导航菜单中，找到并点击 **"预测式外呼"** 菜单项展开子菜单。
2. 在展开的子菜单中，点击 **"预测式任务执行"**。
3. 确认页面已加载到预测式任务执行页面，显示任务列表。

> **宏**: `access_predictive_task_execution` — 从已登录的工作台导航到预测式任务执行页面。

**注意**: "智能作业"菜单下的子菜单展开可能不稳定。如果无法通过"智能作业"→"今日预测外呼"导航，请尝试直接使用左侧导航栏中的"预测式外呼"→"预测式任务执行"路径。

### 3. 设置坐席状态为空闲
1. 在预测式任务执行页面底部，找到小手机控件（状态栏）。
2. 点击小手机控件中的状态下拉按钮，展开状态选项菜单。
3. 在下拉菜单中点击 **"空闲"** 选项。

> **宏**: `set_agent_status_to_idle` — 将坐席状态切换为空闲，以便系统分配外呼任务。

### 4. 执行外呼任务（待探索）
当有可用任务分配时，坐席应：
1. 在任务列表中查看分配的外呼任务。
2. 接听/发起外呼。
3. 通话结束后记录**话后总结**。

> ⚠️ 本次录制中任务列表为空（暂无数据），因此外呼执行和话后总结的步骤尚未录制。

## Inputs
- **username** (string, required) — CRM系统登录用户名
- **password** (string, required) — CRM系统登录密码

## Caveats
- 登录时可能出现验证码，`solve_captcha` 可能需要多次尝试才能通过。
- "智能作业"菜单的子菜单展开行为不稳定，多次点击可能无响应。建议改用"预测式外呼"顶级菜单作为导航入口。
- `access_outbound_tasks` 宏（通过"智能作业"→"今日预测外呼"导航）录制过程中多次失败和重新录制，最终未成功形成可靠流程。请优先使用 `access_predictive_task_execution` 宏。
- 任务列表为空时无法进一步探索外呼执行流程和话后总结功能。
- 底部小手机控件包含多个状态选项：小手机示忙、置忙、空闲、外呼、预测式置忙。坐席应选择"空闲"以接收任务分配。
