# AI IDE 固化脚本生成器 · 设计文档

> 日期：2026-05-15
> 前置文档：`src/designAgent/DESIGN.md`（框架设计）、`docs/探索经验/`（踩坑记录）

---

## 1. 背景与动机

### 1.1 现状

designAgent 的 codegen 阶段由 LLM（synthesizer.py + synth_system.md）自动合成 Playwright 脚本。
经过多轮迭代，synth_system.md 已积累 400+ 行规则（防抽搐、可选弹窗、条件遍历、验证码重试等），
但 LLM 合成仍有以下问题：

| 问题 | 表现 | 根因 |
|------|------|------|
| 规则遵循不稳定 | 同一 evidence，3 次合成可能产出 3 种风格 | LLM 对长 system prompt 的遵从度波动 |
| 误操作忠实固化 | 探索中走错又纠正的步骤被原样翻译进脚本 | LLM 缺乏"去回头路"的深层判断力 |
| 失败修复盲目 | 收到 traceback 后修复方向可能偏（如把 to_be_visible 换成更长 timeout） | LLM 不了解探索经验文档中的踩坑结论 |
| token 限制 | evidence 太长时截断，丢失关键信息 | LLM 上下文窗口有限 |

### 1.2 为什么 AI IDE 更适合

| 维度 | LLM 合成 | AI IDE 生成 |
|------|----------|------------|
| 规则遵循 | 依赖 system prompt，长规则易遗漏 | 可读文件 + 逐条检查，不会遗漏 |
| 上下文 | 受 token 限制，evidence 截断 | 可读完整文件，无限制 |
| 经验积累 | 只在 synth_system.md 中编码 | 可读探索经验文档 13 篇踩坑记录 |
| 失败修复 | 看截断的 traceback，修法可能偏 | 看完整 traceback + 探索经验，精准定位 |
| 一致性 | 每次合成风格不同 | 同一 IDE 同一规则，风格统一 |

### 1.3 核心风险

AI IDE 如果误改框架代码（run.py、synthesizer.py、replayer.py 等），
可能导致整个流水线崩溃，且难以定位原因。
**必须在架构层面做隔离，而非仅靠提示词约束。**

---

## 2. 设计原则

1. **只写产物，不改工具** —— AI IDE 的角色是"脚本生成器"，不是"框架修改者"
2. **断点式流水线** —— 探索和生成是解耦的两个阶段，通过 artifacts 目录传递数据
3. **最小改动** —— 框架代码只加不改，新增 CLI 入口而非修改现有逻辑
4. **可回退** —— AI IDE 生成的脚本不理想时，仍可回退到 LLM 合成路径

---

## 3. 三区隔离模型

```
┌──────────────────────────────────────────────────────────┐
│                   文件系统权限分区                         │
├──────────────────┬───────────────────┬───────────────────┤
│  框架区（只读）    │  规则区（谨慎改）  │  产物区（自由写）   │
├──────────────────┼───────────────────┼───────────────────┤
│ src/designAgent/  │ codegen/prompts/  │ artifacts/        │
│   run.py          │   synth_system.md │   <flow_id>/      │
│   codegen/*.py    │                   │     codegen_      │
│   executor/*.py   │ executor/prompts/ │       sandbox/    │
│   schemas.py      │   som_system.md   │     flows/steps/  │
│   planner/*.py    │ planner/prompts/  │     subtasks/     │
│   memory/*.py     │   planner_        │     state.json    │
│   llm_factory.py  │     system.md     │     plan.json     │
│ browser-use/      │                   │                   │
│ src/autoResearch/  │                   │                   │
│ ocr/              │                   │                   │
├──────────────────┼───────────────────┼───────────────────┤
│ AI IDE: 禁止修改  │ AI IDE: 需用户确认 │ AI IDE: 完全自由   │
└──────────────────┴───────────────────┴───────────────────┘
```

### 3.1 框架区（只读）

所有 `.py` 文件，AI IDE 只能读取，不能修改。
这包括：
- `src/designAgent/` 下所有 Python 文件
- `browser-use/` 下所有文件
- `src/autoResearch/` 下所有文件
- `ocr/` 下所有文件

### 3.2 规则区（谨慎改）

prompt 模板文件（`.md`），修改需要用户确认：
- `codegen/prompts/synth_system.md` — 合成规则
- `executor/prompts/som_system.md` — SoM 使用规则
- `planner/prompts/planner_system.md` — 任务拆解规则

改错规则文件不会破坏流程（不会导致 Python 报错），
但会影响合成质量。因此允许改但需确认。

### 3.3 产物区（自由写）

`artifacts/<flow_id>/` 下所有文件，AI IDE 可自由读写：
- `codegen_sandbox/T01/step_iter_1.py` — AI IDE 生成的脚本
- `flows/steps/01_xxx.py` — 最终确认的脚本
- `state.json` — 可更新 codegen_passed 状态

---

## 4. 断点式流水线

### 4.1 整体流程

```
阶段1: 探索（框架自动）
  python -m src.designAgent.run --config jd_login
  → perceive + run(browser-use) + verify
  → LLM codegen 也跑（允许失败）
  → 产物：evidence.json + state.json + steps 截图

          │ codegen 失败 或 质量不满意
          ▼

阶段2: AI IDE 离线生成（只读 evidence，只写脚本）
  1. 读 evidence.json（完整轨迹）
  2. 读 synth_system.md（规则 checkList）
  3. 读探索经验文档（踩坑知识）
  4. 生成脚本 → 写入 codegen_sandbox/T01/step_iter_1.py
  5. 触发 replay 验证
  6. 失败 → 读 traceback → 修复 → 重试
  7. 成功 → 拷贝到 flows/steps/01_xxx.py
  8. 更新 state.json

          │ 所有 subtask 脚本都通过
          ▼

阶段3: 串联回放（框架自动）
  python -m src.designAgent.run --resume <flow_id>
  → 框架从 storage_state 链恢复
  → 跑 main.py 一键回放验证
```

### 4.2 为什么是"离线"而非"在线"

| 在线模式（AI IDE 在 run.py 进程内） | 离线模式（AI IDE 在 run.py 外） |
|---|---|
| BrowserSession 活着，超时/WS 断连风险 | BrowserSession 已关闭，无超时风险 |
| AI IDE 可能误改 run.py 源码"修复"问题 | AI IDE 只能看到 artifacts，天然隔离 |
| 需要改 run.py 加"暂停等 AI IDE"逻辑 | 不改框架，利用 --resume |
| 复杂度高，调试困难 | 简单，阶段间通过文件系统解耦 |

### 4.3 AI IDE 在阶段2 的工作流

```
AI IDE 收到任务："为 T01 生成固化脚本"

Step 1: 读取输入
  ├── artifacts/<flow_id>/subtasks/T01/evidence.json   ← 完整轨迹
  ├── src/designAgent/codegen/prompts/synth_system.md   ← 规则 checkList
  └── docs/探索经验/*.md                                ← 踩坑知识

Step 2: 分析 evidence
  ├── 识别 action 序列中的"回头路"步骤 → 跳过
  ├── 识别可选弹窗关闭操作 → try/except
  ├── 识别验证码重试模式 → for loop + solve_captcha
  ├── 识别条件遍历模式 → while + break
  ├── 判断安全区域 vs 危险区域 → click vs to_be_attached+click(force=True)
  └── 选择 locator（ax_name > placeholder > id > name > xpath）

Step 3: 生成脚本
  └── 写入 artifacts/<flow_id>/codegen_sandbox/T01/step_iter_1.py

Step 4: 验证
  ├── 调用 --replay-step 触发 sandbox replay
  ├── 读 ReplayReport
  ├── 成功 → 更新 state.json, 拷贝到 flows/steps/
  └── 失败 → 读 traceback，回到 Step 2 修复
```

---

## 5. 新增 CLI 入口：--replay-step

### 5.1 为什么需要

AI IDE 生成脚本后，需要独立触发 sandbox replay 验证。
当前 `replay_in_sandbox` 只在 `run.py` 主循环内部调用。
`--resume` 会重跑整个 subtask 循环，不适合单步验证。

### 5.2 接口设计

```bash
python -m src.designAgent.run \
    --replay-step <flow_id> <subtask_id> [iteration]

# 示例
python -m src.designAgent.run --replay-step 20260515_jd_login_yxka T01 1
python -m src.designAgent.run --replay-step 20260515_jd_login_yxka T02
```

### 5.3 行为

1. 读取 `artifacts/<flow_id>/` 下的 state.json 和 config.yaml
2. 定位 `codegen_sandbox/<subtask_id>/step_iter_<iteration>.py`（iteration 省略默认为 1）
3. 调用 `replay_in_sandbox()` 执行沙箱回放
4. 输出 ReplayReport 到 stdout（JSON 格式）
5. **不改 state.json** — 纯验证，不污染状态
6. 返回码：0=成功，1=回放失败

### 5.4 实现范围

在 `run.py` 的 `_cli()` 函数中新增参数和分支：

```python
ap.add_argument("--replay-step", nargs="+",
                help="flow_id subtask_id [iteration] — 单步回放验证")

# 在 _cli() 中
if args.replay_step:
    asyncio.run(_replay_step(args.replay_step))
    return
```

新增 `_replay_step()` 函数，约 50 行，只读 artifacts 调用已有 `replay_in_sandbox()`。
**不改任何现有函数。**

---

## 6. AI IDE 生成脚本时的规则执行

### 6.1 synth_system.md 作为 CheckList

AI IDE 生成脚本前，必须逐条检查 synth_system.md 中的规则。
这不是可选的"参考"，而是强制的"checkList"。

关键规则摘要（详细版见 synth_system.md）：

| # | 规则 | 检查点 |
|---|------|--------|
| 1 | secret 占位符 → `env['KEY']` | 脚本中无明文凭据 |
| 2 | 去回头路 | 同元素同 action 只保留最后一次（条件遍历例外） |
| 3 | 提交后 sleep(3) | 无 `wait_for_load_state("networkidle")` |
| 4 | expect 必须显式 timeout | 所有 expect 有 `timeout=` 参数 |
| 5 | 安全区域 click / 危险区域 to_be_attached+click(force=True) | 按 DOM 位置区分 |
| 6 | 可选弹窗 try/except | 关闭弹窗操作有 timeout=5000 + pass |
| 7 | 验证码用 solve_captcha | 无硬编码识别结果 |
| 8 | 条件遍历用 count() 获取选项数 | 无硬编码 N |
| 9 | locator 优先级 | ax_name > placeholder > id > name > xpath |
| 10 | strict mode 消歧 | 通用名加组合属性限定 |

### 6.2 探索经验文档作为知识增强

AI IDE 应在生成脚本前浏览 `docs/探索经验/` 目录，
特别是以下高频踩坑文档：

| 文档 | 核心教训 |
|------|---------|
| `2026-05-14_SPA防抽搐策略与动态数据固化问题.md` | to_be_attached + click(force=True) 替代 to_be_visible + click |
| `2026-05-13_codegen回放失败分析与可选弹窗模式.md` | 弹窗关闭必须 try/except，误操作步骤不应被固化 |
| `2026-05-09_designAgent固化脚本进程与等待问题排查.md` | 禁止 networkidle，用 asyncio.sleep |
| `2026-05-12_子进程隔离解决browser_close卡死.md` | 沙箱回放已在子进程中，无需担心 |

### 6.3 输出契约

生成的脚本必须满足与 LLM 合成相同的契约：

```python
import asyncio
from playwright.async_api import Page, expect

async def run(page: Page, env: dict[str, str]) -> None:
    ...
```

- 唯一对外函数：`async def run(page, env)`
- 不含 `if __name__ == "__main__"`
- 不含 LLM 调用、browser-use 依赖
- 纯确定性 Playwright 操作

---

## 7. 防遗忘机制

### 7.1 JoyCode Rules（硬约束）

在 `.joycode/rules/` 下创建规则文件，AI IDE 每次对话自动加载：

**文件：`.joycode/rules/designagent-isolation.md`**

```markdown
# designAgent 框架隔离规则

## 禁止修改
- src/designAgent/ 下所有 .py 文件
- browser-use/ 下所有文件
- src/autoResearch/ 下所有文件
- ocr/ 下所有文件

## 修改需用户确认
- src/designAgent/codegen/prompts/synth_system.md
- src/designAgent/executor/prompts/som_system.md

## 自由读写
- src/designAgent/artifacts/ 下所有文件

## AI IDE 角色
- 角色：固化脚本生成器
- 输入：evidence.json + synth_system.md + 探索经验文档
- 输出：artifacts/<flow_id>/ 下的 Playwright 脚本
- 边界：只写产物，不改工具
```

### 7.2 Memory 锚点

在 `.joycode/memory/` 下记录项目关键知识：

- AI IDE 角色 = 脚本生成器，边界 = artifacts 目录
- 失败修复时只改 artifacts 下的脚本文件
- synth_system.md 是共享规则，修改前必须讨论
- 框架区 .py 文件绝对不能改

### 7.3 生成前强制读规则

AI IDE 在每次生成脚本前，执行以下读取序列（不可跳过）：

1. 读 `synth_system.md` — 作为 checkList
2. 读 `evidence.json` — 作为输入
3. 读相关探索经验文档 — 作为知识增强

---

## 8. 与 LLM 合成的共存策略

### 8.1 双路径并存

```
evidence.json ──┬── LLM synth_step_code() ──→ step_iter_LLM.py
                │
                └── AI IDE 生成 ──────────→ step_iter_1.py
```

- LLM 路径继续保留，`run.py` 默认仍走 LLM 合成
- AI IDE 路径是离线的、手动触发的增强方案
- 两条路径生成的脚本格式完全相同，都满足 `async def run(page, env)` 契约
- 最终选哪条路径的脚本，由 state.json 中的 codegen_passed 决定

### 8.2 何时选择 AI IDE 路径

| 场景 | 选择 |
|------|------|
| LLM 合成 3 轮都失败 | 切换到 AI IDE |
| LLM 合成通过但 judge 不满意 | 可尝试 AI IDE（更精准的 locator 选择） |
| 新 subtask 类型（LLM 未见过） | 优先 AI IDE（可利用探索经验） |
| 简单表单（LLM 已稳定处理） | 继续用 LLM（更快，无需人工介入） |

### 8.3 回退到 LLM 路径

如果 AI IDE 生成的脚本也不理想：
1. 删除 AI IDE 写入的 `codegen_sandbox/T01/step_iter_1.py`
2. `--resume` 重跑，框架会重新走 LLM 合成路径

---

## 9. 实施计划

### Phase 1：基础设施（不改框架）

- [ ] 创建 `.joycode/rules/designagent-isolation.md`（权限分区规则）
- [ ] 创建 `.joycode/memory/` 下的锚点文件（角色、边界、经验）
- [ ] 验证 `--resume` 能在 codegen 失败后正确暂停

### Phase 2：replay 单步入口（最小框架改动）

- [ ] 在 `run.py` 新增 `--replay-step` 参数和 `_replay_step()` 函数
- [ ] 约 50 行新增代码，不改任何现有函数
- [ ] 测试：`python -m src.designAgent.run --replay-step <flow_id> T01`

### Phase 3：AI IDE 首次生成

- [ ] 跑一次完整探索，得到 evidence.json
- [ ] AI IDE 读 evidence + synth_system.md + 探索经验
- [ ] 生成脚本，写入 codegen_sandbox
- [ ] 用 `--replay-step` 验证
- [ ] 失败 → 修复 → 重试循环

### Phase 4：state.json 更新与串联

- [ ] AI IDE 验证通过后，更新 state.json（codegen_passed=True）
- [ ] 拷贝脚本到 flows/steps/
- [ ] 所有 subtask 通过后，`--resume` 跑 main.py 串联回放

---

## 10. 风险与缓解

| 风险 | 缓解 |
|------|------|
| AI IDE 遗忘规则，直接改框架 | JoyCode Rules 硬约束 + memory 锚点 |
| AI IDE 生成的脚本格式不对 | 生成后做契约校验（`async def run` 存在性检查） |
| replay 子进程卡死 | 已有三层超时机制（page_run_timeout / close_with_timeout / subprocess_timeout） |
| storage_state 过期 | 阶段3 串联回放前先用 bootstrap 重新登录 |
| AI IDE 多轮修复仍失败 | 回退到 LLM 合成路径，或人工介入 |