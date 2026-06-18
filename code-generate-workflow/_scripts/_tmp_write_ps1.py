import os

p = r'D:\Workspace\Projects\Test\claude_test_tool\run-claude-codegen.ps1'
lines = [
    '$env:ANTHROPIC_BASE_URL = "https://token-plan-cn.xiaomimimo.com/anthropic"',
    '$env:ANTHROPIC_API_KEY = "tp-c62z6aap7kr6yj2hzl47ifnfnfp91y23c31m8jbz0ui3bjmc"',
    '',
    '$query = $args -join \' \'',
    'claude -p "@codegen $query" --max-turns 40 --permission-mode bypassPermissions',
    ''
]
with open(p, 'w', newline='\n') as f:
    f.write(os.linesep.join(lines))
print('done')