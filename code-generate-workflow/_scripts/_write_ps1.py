import pathlib

content = '''$env:ANTHROPIC_BASE_URL = "https://token-plan-cn.xiaomimimo.com/anthropic"
$env:ANTHROPIC_API_KEY = "tp-c62z6aap7kr6yj2hzl47ifnfnfp91y23c31m8jbz0ui3bjmc"

$query = $args -join ' '
claude -p "@codegen $query" --model mimo-v2.5 --max-turns 40 --permission-mode bypassPermissions --output-format stream-json --verbose
'''

target = pathlib.Path(r"D:\Workspace\Projects\Test\claude_test_tool\run-claude-codegen.ps1")
target.write_text(content, encoding="utf-8")
print(f"Written {target.stat().st_size} bytes to {target}")