# codegen Agent 实测记录（2026-05-19）

> 本文档记录 codegen agent（Claude Code 子代理）从编写、调试到端到端测试的完整过程。
> 供新对话继续工作时快速恢复上下文。

---

## 1. 背景

`docs/主进程和claudecode协同架构设计/文件契约与交付约定.md` 定义了 AI IDE codegen 交付契约：
- 脚本交付到 `artifacts/<flow_id>/flows/steps/<序号>_<slug>.py`
- `state.json` 中对应 subtask 的 `codegen_passed` 改为 `true`
- 主进程 `--resume` 时跳过已交付的 subtask

契约已定义，但还没实测过。本次工作是：编写 codegen agent 定义、运行 Claude Code 测试、拷贝产物回主仓库验证。

---

## 2. codegen.md 编写与迭代

### 2.1 初版

文件位置：`D:\Workspace\Projects\Test\claude_test_tool\.claude\agents\codegen.md`

用 `_write_codegen_md.py` 生成，内容包括：
- YAML 前置：name, description, model, allowed-tools, permission-mode
- 角色定义、隔离规则、生成流程（6步：读取输入→生成脚本→写入脚本→测试→迭代修复→交付）

### 2.2 关键改动

**改动1：模型名修正**
- 初版写了 `model: mimo-v2.5-pro`，但实际模型名是 `mimo-v2.5`
- 报错：`There's an issue with the selected model (mimo-v2.5-pro). It may not exist or you may not have access to it.`
- 修正：codegen.md 和 run-claude-codegen.ps1 都改为 `mimo-v2.5`

**改动2：测试步骤拆为两层验证**
- 原版步骤4"测试脚本"只有一个回放测试
- 改为：
  - **4.1 回放测试**：`--replay-step` 返回码0 → 进入截图验证
  - **4.2 截图验证**：用 Playwright MCP 截图工具查看页面，对照 `success_signal` 判断业务是否正确
- 原因：回放返回码0只表示脚本没抛异常，不代表业务逻辑正确

**改动3：截图工具说明更新**
- 从"失败时辅助定位"改为"回放通过后确认业务逻辑正确"

**改动4：输出格式**
- 从默认文本输出改为 `--output-format stream-json --verbose` 实时看到中间输出
- 也可用 `--output-format json` 跑完后一次性输出完整 JSON

### 2.3 最终 codegen.md 结构

```
---
name: codegen
description: designAgent 固化脚本生成器
model: mimo-v2.5
allowed-tools: Bash, Read, Edit, Write, Glob, Grep
permission-mode: bypassPermissions
---

# 角色 → # 截图工具 → # 隔离规则 → # 生成流程（6步）
  1. 读取输入（evidence.json + synth_system.md）
  2. 生成脚本（按规则速查）
  3. 写入脚本（codegen_sandbox/）
  4. 测试与验证（4.1 回放 + 4.2 截图）
  5. 迭代修复（最多5轮）
  6. 交付（写正式脚本 + 更新state.json）
```

---

## 3. 实测结果

### 3.1 运行命令

```powershell
cd "D:\Workspace\Projects\Test\claude_test_tool"
.\run-claude-codegen.ps1 "按 CLAUDE.md 规则，读取 evidence.json，生成 T02 Playwright 固化脚本并测试验证，通过后交付"
```

### 3.2 run-claude-codegen.ps1 最终版

```powershell
$env:ANTHROPIC_BASE_URL = "https://token-plan-cn.xiaomimimo.com/anthropic"
$env:ANTHROPIC_API_KEY = "tp-c62z6aap7kr6yj2hzl47ifnfnfp91y23c31m8jbz0ui3bjmc"

$query = $args -join ' '
claude -p "@codegen $query" --model mimo-v2.5 --max-turns 40 --permission-mode bypassPermissions --output-format stream-json --verbose
```

### 3.3 T02 测试结果

```
20轮完成，耗时 147s
- 回放测试通过
- 截图验证通过（页面已进入工作台界面）
- 交付文件写入：artifacts/20260515_132251_jd_login_yxka/flows/steps/02_点击左侧栏对应图标进入人机协同后台滑动页面找到并.py
- state.json 中 T02 codegen_passed = true
- 费用：$0.77
```

---

## 4. 产物拷贝回主仓库

### 4.1 拷贝命令

```cmd
mkdir "D:\Workspace\Projects\code-generate-workflow\src\designAgent\artifacts\20260515_132251_jd_login_yxka\flows\steps" 2>nul
xcopy "D:\Workspace\Projects\Test\claude_test_tool\artifacts\20260515_132251_jd_login_yxka\flows\steps" "D:\Workspace\Projects\code-generate-workflow\src\designAgent\artifacts\20260515_132251_jd_login_yxka\flows\steps\" /E /Y
copy "D:\Workspace\Projects\Test\claude_test_tool\artifacts\20260515_132251_jd_login_yxka\state.json" "D:\Workspace\Projects\code-generate-workflow\src\designAgent\artifacts\20260515_132251_jd_login_yxka\state.json" /Y
```

### 4.2 文件冲突

拷贝后发现主仓库已有旧的 LLM codegen 生成的 T02 脚本：
- `02_点击左侧栏对应图标进入人机协同后台_滑动页面找到并点击工作台.py` (2.1KB) — 旧
- `02_点击左侧栏对应图标进入人机协同后台滑动页面找到并.py` (571B) — 新（AI IDE 交付）

run.py 用 `sorted(steps_dir.glob("02_*.py"))` 匹配，排序后旧文件排在前面（`_` ASCII < `滑`），所以需要删掉旧的。

---

## 5. 当前状态

| 项目 | 状态 |
|------|------|
| codegen.md（agent 定义） | 已完成，在 `D:\Workspace\Projects\Test\claude_test_tool\.claude\agents\codegen.md` |
| _write_codegen_md.py（生成脚本） | 已完成，在 `D:\Workspace\Projects\code-generate-workflow\_write_codegen_md.py` |
| run-claude-codegen.ps1 | 已完成，在 `D:\Workspace\Projects\Test\claude_test_tool\run-claude-codegen.ps1` |
| T01 脚本 | 已交付，codegen_passed=true |
| T02 脚本 | 已交付，codegen_passed=true |
| T03 脚本 | codegen_passed=false，待生成 |
| 产物拷贝回主仓库 | 已完成（需删除旧 T02 脚本） |
| 主仓库 --resume 验证 | **未做** |

---

## 6. 待办（新对话继续）

1. **删除主仓库旧 T02 脚本**：
   ```powershell
   del "D:\Workspace\Projects\code-generate-workflow\src\designAgent\artifacts\20260515_132251_jd_login_yxka\flows\steps\02_点击左侧栏对应图标进入人机协同后台_滑动页面找到并点击工作台.py"
   ```

2. **主仓库 --resume 端到端验证**：
   ```powershell
   cd "D:\Workspace\Projects\code-generate-workflow"
   python -m src.designAgent.run --resume 20260515_132251_jd_login_yxka
   ```
   - 预期：T01/T02 codegen_passed=true → run.py 跳过 LLM 合成，直接用已有脚本
   - 现实：run.py 可能还没有旁路逻辑，需要对 run.py 加代码让 `codegen_passed=true` 时跳过 LLM codegen

3. **给 run.py 加旁路逻辑**（如果 --resume 验证失败）：
   - 在 codegen 阶段检查 `codegen_passed` 和 `flows/steps/<序号>_*.py` 是否存在
   - 都满足则跳过 LLM 合成，直接用已有脚本

4. **继续跑 T03**（可选）：
   ```powershell
   cd "D:\Workspace\Projects\Test\claude_test_tool"
   .\run-claude-codegen.ps1 "按 CLAUDE.md 规则，读取 evidence.json，生成 T03 Playwright 固化脚本并测试验证，通过后交付"
   ```

5. **slug 截断问题**：AI IDE 生成的 slug 比较短（如 T02 只到"找到并"），考虑是否需要调整 codegen.md 中的 `_slugify_for_file` 规则说明，让 AI IDE 生成的文件名与 LLM codegen 保持一致。不过这不影响功能，因为 run.py 是用序号匹配的。