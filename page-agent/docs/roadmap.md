## Page Agent Roadmap

This roadmap captures the directions we want Page Agent to grow in next. It is
organised by **product dimension**, not by sprint or release — each dimension
answers a different question a buyer or operator might ask. Items inside each
dimension are listed in rough priority order, but priority across dimensions
is set per round by what the current demo or customer needs.

Legend used for the visual-expressiveness section:

- **R1** — included in the current visual-expressiveness round (round 1).
- **R2+** — explicitly deferred to a later round; mentioned here so the
  decision is durable and we don't relitigate it next time.

---

## 一、视觉表现力（demo 第一印象）

> **客户视角**：第一次看 demo 的人需要在 30 秒内相信「这个 AI 真的在思考、在
> 学习、在沉淀知识」，而不是「另一个调 LLM 的脚本」。视觉是说服力的载体。

### 1.1 学习轨迹可视化  ·  R1 · P0

页面上以发光节点 + 流光连线实时绘制 agent 走过的路径，节点旁短暂浮出元素文本
标签（例：`dial_button`）。轨迹仅在主世界 `SimulatorMask` 内绘制，不回传给
sidepanel，避免跨世界往返。

- **客户买单理由**：让「AI 在操作」变成肉眼可见的轨迹，把抽象的 agent loop
  转译成可解释的视觉语言。
- **实施切入点**：复用 `SimulatorMask` 现有 `PageAgent::*` 全局事件 listener
  模式，新增 `PageAgent::TrajectoryPoint` / `TrajectoryClear` 两个事件即可。

### 1.2 知识沉淀动画  ·  R1 · P0

每次 `end_macro` 触发，sidepanel 右下角飞出一张 macro 卡片，停留约 3 秒后
缩进 header 的 manifest 按钮，伴随 sonner toast 与按钮 `animate-ping`。主世界
`SimulatorMask` 边缘扫一道彩带表示「学到了」。

- **客户买单理由**：把「学到」这件事从一行 log 升级成有仪式感的入账动画，让
  manifest 不再是看不见的 JSON，而是一个长出来的资产。
- **实施切入点**：复用 `motion/react` + 已挂载的 `sonner`，只新增一个
  `MacroCrystal.tsx` 组件 + 一段 CSS keyframe。

### 1.3 多 tab 鸟瞰时间轴  ·  R1 · P1

sidepanel 顶部出现迷你时间轴，每个 tab 一个 chip（图标 + 标题缩写），当前 tab
高亮，跳转用流光连线表示。

- **客户买单理由**：跨系统外呼 / 录单这类「多 tab 真实业务流」一眼可见，避免
  客户在 demo 中迷失「现在到底在哪个页面」。
- **实施切入点**：`TabsController` 已经持有完整 tabs 状态，本轮把它升级为
  `EventTarget` 即可让 React 订阅。

### 1.4 双视觉语言（学习 / 执行）  ·  R1 · P1

学习模式偏暖橙（OKLch 50°），执行模式偏冷蓝（OKLch 235°），覆盖 cursor glow、
轨迹连线、ActivityCard 高亮、按钮焦点态。

- **客户买单理由**：客户经常分不清「在录」还是「在跑」，颜色语言一刀切给两种
  状态，避免误演示。
- **实施切入点**：在 `index.css` 加 `--accent-execute` / `--accent-learn`
  双 token，sidepanel 根 `<div>` 加 `data-mode={mode}`，主世界监听
  `PageAgent::Mode` 事件同步换色。

### 1.5 失败拟人化（AgentStuckCard）  ·  R1 · P1

连续 ≥ 2 次失败时不再只显示 raw error，而是弹出一张拟人化卡片：「我有点拿不准
这个客户卡片是不是对的，能帮我看看吗？」，附「我来帮忙 / 再试一次 / 跳过」三个
按钮。

- **客户买单理由**：把 agent 的「卡住」变成可协作的求助，让用户从「这玩意儿挂
  了」转变为「我来教它一下」，提高接受度。
- **实施切入点**：复用 `AskUserModal` 视觉骨架 + `pendingQuestion.resolve`
  通道；新增一张 `lib/persona.ts` 错误文案映射表。

### 1.6 Replay 高光回放（30 秒精剪）  ·  R2+

任务结束后自动产出一段 ≤ 30 秒的「轨迹精剪」：跳过等待时间，串起关键节点 +
macro 边界 + ask_user 处的字幕，可分享给同事或客户。

- **客户买单理由**：销售场景里没人想现场看一遍 5 分钟的录制，30 秒高光带字幕
  可以丢进微信群、PPT、企业内 wiki。
- **实施切入点**：`Recorder.atoms` + `history` 已存了所有元数据，本轮先把
  bbox 留在内存，下轮加一层「时间轴 + 关键帧」抽取与 `<canvas>`/`<video>` 输出。

---

## 二、自动学习的普适性（决定客户敢不敢相信）

> **客户视角**：「我们公司这套老 ERP / 旧 CRM / 国产报销系统能用吗？」决定
> 客户是否会把它从 PoC 推进到生产。

### 2.1 Locator 自愈（视觉兜底）

xpath / css / anchor 三层 locator 全部失效时，回退到「截图 + 多模态模型定位」
得到坐标，并把这次成功定位作为新 anchor 写回 manifest。

- **客户买单理由**：业务系统改版是常态，客户最怕「重新录一遍」，自愈意味着
  manifest 是一个会自我修复的资产。
- **实施切入点**：`PageController.getLocatorsForIndex` 已经是 fallback 链入口，
  在末尾加 vision fallback 即可；多模态调用复用 `@page-agent/llms` 客户端。

### 2.2 冷启动通用模式库

把「登录表单、列表筛选、分页、表格行点击、Tab 切换、文件上传、确认弹窗」等通
用模式预置成 macro 模板，新业务系统第一次接入时直接套用，缩短从 0 到第一份
manifest 的距离。

- **客户买单理由**：第一次接入新系统不再需要「学半天」，30 分钟出第一个可用
  manifest 是销售里能讲出口的承诺。
- **实施切入点**：`ToolSetManifest` schema 已支持引用，新增一个
  `packages/toolset/templates/` 目录承载预置模板。

### 2.3 多模态兜底定位

agent 在 DOM 里找不到目标时，截图给视觉模型让它框出位置，再用相对坐标点击。
保证「肉眼可见但 DOM 难找」（canvas、iframe、shadow DOM）的元素也能操作。

- **客户买单理由**：很多老国产系统是 canvas 渲染或非标准 webview，纯 DOM agent
  会卡在演示开头。视觉兜底是这类客户能用的前提。
- **实施切入点**：和 2.1 共用底座，区别在于触发时机（2.1 是 locator 失效，2.3
  是 LLM 主动声明「我看不见」）。

### 2.4 抗动态页面 `wait_for_state`

把「等到列表加载完 / 等到 toast 消失 / 等到 modal 关闭」抽象成 macro 内置的
等待原语，避免硬编码 sleep 也避免无限等。

- **客户买单理由**：业务系统普遍有异步加载，没有可靠的 wait 就没有可靠的
  自动化，客户用一次踩一次坑。
- **实施切入点**：`PageController` 已有 DOM 监听点，扩出 `waitForSelector` /
  `waitForStateName`，并在 `ToolSetManifest` 的 macro step 里允许声明
  `await: { state: 'list_loaded', timeoutMs: 10000 }`。

### 2.5 跨系统 macro 迁移

把「打开新建客户表单 → 填字段 → 提交」这种结构相似但 locator 不同的 macro，
通过字段语义对齐迁移到新系统，第一次跑由人工修正后定型。

- **客户买单理由**：集团客户旗下有多个相似 CRM 时，迁移成本是真金白银。
- **实施切入点**：先要求 manifest 中的 `atomicAction` 描述包含语义标签（如
  `field:phone`、`action:save`），后续做基于语义匹配的迁移工具。

---

## 三、可信度 / 可控性（决定敢不敢上生产）

> **客户视角**：合规、风控、IT 安全要先点头，agent 才能从演示走向生产。

### 3.1 Dry-run 模式

执行 manifest 时只打印「将要做什么」+ 高亮目标元素，但不真正点击 / 输入。用于
新 manifest 上线前的演练。

- **客户买单理由**：上线前可以让业务方 owner 自己「过一遍」，规避真实数据
  事故。
- **实施切入点**：`PageController` 的 click/input 已经走单一接口，加一个
  `dryRun` 标志即可整条链短路 + 改走视觉高亮。

### 3.2 风险动作自动识别

「发送、付款、删除、提交」等关键词触发的 macro 自动 `ask_user` 二次确认，可
按业务系统配置白名单。

- **客户买单理由**：合规和审计天然喜欢「人工二次确认」点位，是 agent 进生产的
  最低门槛。
- **实施切入点**：`buildExecutorSystemPrompt` 已有 destructive action 语句，
  这一步是把 prompt 软约束变成 manifest 内显式标注 + 运行时硬卡点。

### 3.3 审计日志 + 重放

每次任务执行落盘 trace（输入、tool call、tool 结果、最终结论），可按任务 id
重新打开 sidepanel 看回放。

- **客户买单理由**：出事故时需要「这玩意儿那一步到底干了什么」，没有审计的
  agent 在金融、政府场景里寸步难行。
- **实施切入点**：`history` 已经在内存里完整记录，只需要持久化 + 一个查看页面。

### 3.4 失败分层恢复

把失败分成「页面状态错位 / locator 失效 / LLM 决策错误 / 业务规则不允许」四
类，每类有独立的恢复策略（重试 / 自愈 / 反思 / 求助）。

- **客户买单理由**：现在的「连续失败弹卡片」是粗粒度兜底，分层恢复决定 agent
  在生产的有效率。
- **实施切入点**：`PageAgentCore` 的 retry 路径已经识别出部分类别，扩成显式
  分类 + 策略表。

### 3.5 执行边界配置

manifest 增加「允许的域名 / 禁止访问的 URL pattern / 单任务最大 step / 每日
最大 token」等硬上限。

- **客户买单理由**：IT 安全和成本治理同时要这一项。
- **实施切入点**：在 `ToolSetManifest` schema 加 `policy` 段，
  `PageAgentCore` 主循环里每步 check 一次。

---

## 四、协作 / 知识资产（用得越久越值钱）

> **客户视角**：单点工具用一年还是单点工具，但「知识资产」用一年会越积越厚，
> 决定续约。

### 4.1 Manifest 仓库 + 版本管理

manifest 不再是本地下载，而是登录后从公司仓库 pull / push，自带版本号、作者、
变更历史。

- **客户买单理由**：把「学到的东西」从单机文件升级为团队资产，是把 agent 塞进
  企业 SaaS 的关键叙事。
- **实施切入点**：`@page-agent/mcp` 已经预留了 server-side 适配位，仓库 API
  从这里起步。

### 4.2 Macro 评分 + 推荐

执行结果反哺 manifest：成功率 / 平均耗时 / 用户修正次数沉淀为 macro 评分，
sidepanel 优先推荐高分 macro。

- **客户买单理由**：让 manifest 自己变好，是真正的「数据飞轮」，可以写在合同
  里。
- **实施切入点**：和 3.3 审计日志共用 trace，一个聚合层即可。

### 4.3 PR 式 Review 流程

新录制的 macro 不直接进主 manifest，而是先进 staging，由业务 owner review 后
合并。

- **客户买单理由**：合规客户会要求「生产 manifest 必须有人 review」。
- **实施切入点**：和 4.1 仓库一起设计，仓库自带 review state machine。

### 4.4 跨系统编排（Workflow）

允许把「CRM 找客户 → ERP 查订单 → 邮件系统发跟进」串成一个跨系统 workflow，
每段调用对应系统的 manifest。

- **客户买单理由**：这是把单点 agent 变成「业务流自动化」的入口，TAM 一个数
  量级跳跃。
- **实施切入点**：`MultiPageAgent` 已经有跨 tab 能力，workflow 是它之上的一层
  调度。

### 4.5 任务模板市场

把客户写过的高频任务模板化（「拉昨日新增客户做电话回访」），其他人可以一键
复用。

- **客户买单理由**：让「老员工的肌肉记忆」可分发，是企业内培训成本最直接的
  减法。
- **实施切入点**：模板是 (任务文案 + 引用的 manifest 列表 + 默认输入参数) 的
  组合，schema 简单。

---

## 五、任务输入端体验（决定使用频率）

> **客户视角**：用得越顺手就用得越频繁；输入端摩擦决定 agent 是被「打开一次
> 就忘」还是「天天都开」。

### 5.1 指代式输入（点选 + 文本）

用户在页面上框选一个客户卡片，再说「给这个客户打电话」，agent 自动把框选元素
作为参数传给 macro。

- **客户买单理由**：自然语言里「这个 / 那个」最常见，没有指代支持就要每次复
  述名字。
- **实施切入点**：`PageController` 已能拿到点击坐标 / 文本，新增一个「指代
  捕获」UI 模式即可。

### 5.2 语音输入

侧边栏接 Web Speech API，录音转文字直接当 prompt。

- **客户买单理由**：销售 / 客服在打电话同时操作 CRM，键盘被占用，语音是真实
  使用场景。
- **实施切入点**：sidepanel 输入框旁加麦克风按钮，浏览器原生 API 即可。

### 5.3 触发器（定时 / 邮件 / 文件 / Webhook）

不是只能由人发起任务，可以「每天 9 点跑一次」「收到某邮件就跑」「Excel 上传
就跑」。

- **客户买单理由**：把 agent 从「桌面助理」升级为「无人值守流水线」。
- **实施切入点**：扩展的 background SW 已经常驻，加上调度即可；外部触发器走
  `@page-agent/mcp`。

### 5.4 批量数据驱动（Excel）

上传 Excel，每行作为一次任务输入，跑完导出结果列。

- **客户买单理由**：销售外呼、客户清洗、批量录单都是真实需求。
- **实施切入点**：`PageAgentCore` 主循环加一层 batch 调度，复用同一份 manifest。

### 5.5 任务历史一键重跑

历史任务打开后多一个「同样输入再跑一次 / 改个参数再跑一次」按钮。

- **客户买单理由**：典型办公流程是「每周一重复一遍」，重跑按钮直接 -50% 摩擦。
- **实施切入点**：`history` 已存了完整 prompt + manifest 引用，UI 上加按钮即可。

---

## 六、企业级 / 商业化（决定能不能签合同）

> **客户视角**：技术再炫，过不了采购、IT、安全、财务四道关，合同签不下来。

### 6.1 私有化部署

LLM 网关、manifest 仓库、审计日志全部可以部署到客户内网，不出网。

- **客户买单理由**：金融、政企、医疗这三大块明确要求数据不出内网。
- **实施切入点**：`@page-agent/llms` 已经是 OpenAI-compatible，把 endpoint
  做成可配；仓库 + 审计走 4.1 / 3.3 自带的服务化形态。

### 6.2 数据脱敏管线

发送到 LLM 前自动识别并替换手机号 / 身份证 / 邮箱 / 金额，返回时再还原。

- **客户买单理由**：合规直接要的能力，没有这条很多客户连 PoC 都不允许。
- **实施切入点**：`@page-agent/llms` 拦截器位置最合适，做一层中间件。

### 6.3 SSO / 企业认证

支持 OIDC / SAML 登录，按角色限制可见的 manifest 与可执行的 macro。

- **客户买单理由**：企业 IT 一定会问，没有 SSO = 没有合同。
- **实施切入点**：sidepanel + 仓库后端的认证层。

### 6.4 Token 成本治理

按用户 / 部门 / manifest / 任务维度统计 token 消耗，超阈值告警，可设预算。

- **客户买单理由**：CFO 要这一条；同时也能让客户对 agent 的 ROI 有数。
- **实施切入点**：`@page-agent/llms` 已经是统一出口，加 metrics + 配额。

### 6.5 多浏览器 / 远程模式

不止 Chrome 扩展，可在远程容器里跑（例：Browserless / Playwright pool），
sidepanel 变成一个「客户端」，agent 在云端执行。

- **客户买单理由**：当客户想批量并行（5 个客服同时跑同样任务）时，本地 Chrome
  扩展受限，远程模式是必须。
- **实施切入点**：`PageController` 接口纯异步，本来就支持替换底层；远程模式
  是新增一个 `RemotePageController` 实现。

---

## 维度与轮次的关系

任意一轮的 OKR 通常会从多个维度各挑 1~2 项，避免单维度 over-invest 而其他维
度空转。当前正在进行的 R1 几乎完全押在「视觉表现力」上，是因为这一轮目标是
**销售可拿出去演示**；R2 起会向「普适性」和「可信度」倾斜，对应「让客户敢真
用」。
