import os

p = r'D:\Workspace\Projects\Test\claude_test_tool\CLAUDE.md'
content = """# 项目规则

## 隔离规则（硬约束）

- 只在 artifacts/ 目录下写入文件
- 禁止修改 src/designAgent/ 下任何 .py 文件
- 禁止修改 browser-use/ 下任何文件
- 失败修复时只改 codegen_sandbox/ 下的脚本
- 脚本反复失败（5轮）则标记失败并停止

## 环境变量

凭据从 `.env` 加载，固化脚本中用 `env['KEY']` 引用，禁止明文凭据。

## 测试命令

```bash
python -m src.designAgent.run --replay-step <flow_id> <subtask_id> <iteration>
```
"""

with open(p, 'w', encoding='utf-8', newline='\n') as f:
    f.write(content)
print('done')