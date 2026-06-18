# ⚠️ 最高优先级强制规则（必须严格遵守，违者直接退出任务）
## 核心代码保护规则
1. **绝对禁止修改任何核心脚手架代码**，包括但不限于 `src/designAgent/` 下的所有文件、哈希校验逻辑、`_replay_step` 函数等。
2. 任何情况下都不能修改核心代码，宁可任务失败、报错退出，也不能动核心代码。
3. 如果任务需要修改核心代码才能完成，必须先明确询问用户，得到用户书面许可才能修改，否则直接退出任务，报错：`"禁止修改核心脚手架代码，任务终止"`。
4. 禁止绕过哈希校验逻辑，禁止修改校验规则，禁止修改文件路径。

## 工作区对齐规则
1. 本工作区的所有核心代码必须和主工作区（`D:\Workspace\Projects\AiIDEPlusBrowroserUse`）完全一致，不能有任何差异。
2. `--replay-step` 行为必须和主工作区完全一致：不继承前序状态、不修改起始URL、每次从头执行完整流程。
3. 所有生成的固化脚本必须兼容主工作区，不需要任何修改就能在主工作区直接运行。

# 项目规则

## 隔离规则（硬约束）

- 只在 artifacts/ 目录和 截图/ 目录下写入文件
- 禁止修改 src/designAgent/ 下任何 .py 文件
- 失败修复时只改 codegen_sandbox/ 下的脚本
- 脚本反复失败（5轮）则标记失败并停止

## 目录结构

- `artifacts/<flow_id>/codegen_sandbox/<T>/` — 迭代工坊，生成和测试过程中写入
- `artifacts/<flow_id>/flows/steps/` — 正式交付目录，测试通过后写入
- `artifacts/<flow_id>/state.json` — 状态标记，交付后更新 codegen_passed

## 环境变量

凭据从 `.env` 加载，固化脚本中用 `env['KEY']` 引用，禁止明文凭据。

## 测试命令

```bash
python -m src.designAgent.replay_step_cli <flow_id> <subtask_id> <iteration>
```

## 交付要求

测试通过后必须：
1. 将脚本写入 `artifacts/<flow_id>/flows/steps/<序号>_<slug>.py`
2. 更新 `state.json` 中对应 subtask 的 `codegen_passed` 为 `true`

详见 `.claude/agents/codegen.md` 步骤 6。
