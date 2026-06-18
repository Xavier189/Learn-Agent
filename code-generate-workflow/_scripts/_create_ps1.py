import pathlib

content = """\
$env:ANTHROPIC_BASE_URL = "https://token-plan-cn.xiaomimimo.com/anthropic"
$env:ANTHROPIC_MODEL = "mimo-v2.5-pro"
$env:ANTHROPIC_API_KEY = "tp-c62z6aap7kr6yj2hzl47ifnfnfp91y23c31m8jbz0ui3bjmc"

claude -p --model mimo-v2.5-pro --max-turns 20 ($args -join ' ')
"""

target = pathlib.Path(r"D:\Workspace\Projects\Test\claude_test_tool\run-claude-codegen.ps1")
target.write_text(content, encoding="utf-8")
print(f"Written to {target}")