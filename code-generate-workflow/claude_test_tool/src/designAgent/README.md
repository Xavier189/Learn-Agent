# designAgent

> 自然语言描述流程 → Agent 拆解 → browser-use（SoM 定位）逐步执行 → 成功子任务**固化为 Playwright 脚本** → 全流程跑通后产出 `main.py` 一键回放。

完整设计见 [`DESIGN.md`](./DESIGN.md)。本 README 只列**目录、接口、运行方式**。

---

## 目录

```
src/designAgent/
├── DESIGN.md             ← 架构 / 数据流 / SoM 集成 / 路线图
├── README.md             ← 本文件（速查）
├── run.py                ← CLI 入口
├── schemas.py            ← Pydantic 契约（Plan/Subtask/Verify/ExecutionResult/LocatorDecision/...）
│
├── planner/              ← NL → Plan
│   ├── planner.py
│   └── prompts/planner_system.md
│
├── executor/             ← 单 subtask 的 perceive/run/verify
│   ├── perceiver.py      ← 复用 autoResearch/labE00.capture + visualize_som
│   ├── som_runner.py     ← 把 SoM 截图注入 browser-use Agent
│   ├── verifier.py       ← VerifySpec 断言
│   └── prompts/som_system.md
│
├── codegen/              ← ExecutionResult → Playwright 脚本
│   ├── locator_resolver.py
│   ├── action_translator.py
│   └── flow_writer.py
│
├── memory/               ← FlowState 持久化（断点续跑）
│   └── store.py
│
├── prompts/              ← 共享 prompt（占位）
└── artifacts/            ← 运行产物（自动生成，gitignore 友好）
    └── <flow_id>/
        ├── plan.json
        ├── state.json
        ├── subtasks/<Tid>/steps/<NNN>/screenshot_som.png ...
        └── flows/
            ├── steps/01_xxx.py 02_xxx.py ...
            └── main.py
```

---

## 关键依赖

- **browser-use**（`browser-use/`）：Agent loop 与浏览器抽象。**不改源码**，仅 monkey-patch 注入 SoM 截图。
- **autoResearch/labE00**：`capture.py` + `visualize_som.py` 是 perceiver 的实现底座，DPR 已用 CDP 真值修复。
- **playwright**：codegen 的目标产物运行依赖。

---

## 运行（v0.1 stub 阶段）

```bash
# 新建 flow
python -m src.designAgent.run \
    --prompt "登录言犀并进入工作台首页" \
    --url    https://yxka-open.jd.com/signin

# 断点续跑
python -m src.designAgent.run --resume 20260427_153012_flow
```

> v0.1 还在脚手架阶段：编排骨架可跑通，但 planner / som_runner / verifier 等内部为 stub，会在某一步抛 `NotImplementedError`。按 [`DESIGN.md`](./DESIGN.md) §7 里程碑 M1→M5 渐进填肉。

---

## 与既有代码的关系（速查）

| 文件 / 目录 | 在新框架的角色 |
|---|---|
| `src/autoResearch/labE00/capture.py` | perceiver 转调 |
| `src/autoResearch/labE00/visualize_som.py` | 直接复用（capture 内部已经会调 draw_som） |
| `src/autoResearch/labE00/locator.py` | locator_resolver 借鉴语义反查思路 |
| `src/loginWithPrompt/` | 反例参考——designAgent 必须**避免**那种硬编码超长 prompt |
| `browser-use/` | 黑盒依赖 + 一处 monkey-patch |

---

## 里程碑（来自 DESIGN.md §7）

- [ ] **M1** Planner：把示例 prompt 拆成 2 个 subtask，输出可读 plan.json
- [ ] **M2** T01 用 SoM 走完登录，verify 通过；现场截图含 SoM 编号
- [ ] **M3** T01 codegen → `01_login.py`，独立可跑
- [ ] **M4** T02 同上
- [ ] **M5** `main.py` 串起所有 step，clean profile 一键回放

---

## 设计准则（不要破坏）

1. **不改 browser-use 源码**——只走 monkey-patch / wrapper。
2. **不写硬编码超长 prompt**——所有 prompt 留在 `prompts/*.md`，可独立 review。
3. **跨模块对象走 schemas.py**——禁止裸 dict。
4. **每个 subtask 都要有 verify**——没 verify 的步骤不接受 codegen。
5. **codegen 输出必须能独立跑**——不准依赖 designAgent 运行时上下文。