import pathlib

content = '''# 项目规则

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
python -m src.designAgent.run --replay-step <flow_id> <subtask_id> <iteration>
```

## 交付要求

测试通过后必须：
1. 将脚本写入 `artifacts/<flow_id>/flows/steps/<序号>_<slug>.py`
2. 更新 `state.json` 中对应 subtask 的 `codegen_passed` 为 `true`

详见 `.claude/agents/codegen.md` 步骤 6。
'''

target = pathlib.Path(r"D:\Workspace\Projects\Test\claude_test_tool\CLAUDE.md")
target.write_text(content, encoding="utf-8")
print(f"Written {target.stat().st_size} bytes to {target}")