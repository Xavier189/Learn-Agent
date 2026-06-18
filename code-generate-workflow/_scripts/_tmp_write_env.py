import os

p = r'D:\Workspace\Projects\Test\claude_test_tool\.env'
lines = [
    'DASHSCOPE_API_KEY=ark-63fb4511-8450-40e4-b169-0724c19e6e08-8c573',
    'DASHSCOPE_BASE_URL=https://ark.cn-beijing.volces.com/api/coding/v3',
    'DASHSCOPE_MODEL=doubao-seed-2.0-pro',
    '',
    '#DASHSCOPE_API_KEY=sk-ab764ff4693a43c49578d7b968a8f9d5',
    '#DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1',
    '#DASHSCOPE_MODEL=qwen3.6-plus',
    '',
    '#DASHSCOPE_API_KEY=AIzaSyCvv5RP_QKO6xu7PD0_GGvF9kRMieyr5Fg',
    '#DASHSCOPE_BASE_URL=https://generativelanguage.googleapis.com/v1beta/',
    '#DASHSCOPE_MODEL=Gemini 3 Flash',
    '',
    '#DASHSCOPE_API_KEY=tp-c62z6aap7kr6yj2hzl47ifnfnfp91y23c31m8jbz0ui3bjmc',
    '#DASHSCOPE_BASE_URL=https://api.xiaomimimo.com/v1',
    '#DASHSCOPE_MODEL=mimo-v2.5-pro',
    '',
    'JD_YXKA_USERNAME=agentClaw',
    'JD_YXKA_PASSWORD=Aa123456',
    '',
    '# browser-use timeout config (seconds)',
    'TIMEOUT_ScreenshotEvent=30',
    '',
    '',
]
with open(p, 'w', encoding='utf-8', newline='\n') as f:
    f.write('\n'.join(lines))
print('done')