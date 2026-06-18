# 经验总结：Claude Code 作为 AI IDE codegen 后端

## 日期
2026-05-15

## 背景

designAgent 的 codegen 阶段由 LLM（synthesizer.py + synth_system.md）自动合成 Playwright 脚本，但存在规则遵循不稳定、失败修复盲目等问题。探索用 AI IDE 替代纯 LLM 合成，最终确定用 Claude Code CLI 作为 codegen 后端。

## 探索过程

### 1. AI IDE 的核心价值

初期认为 AI IDE 的优势是"上下文增强"（读完整文件、读探索经验文档），但经过讨论发现：

**AI IDE 的核心价值不是上下文增强，而是能自己测试并迭代。**

现有 LLM codegen 流程：run.py 调 LLM → 生成脚本 → run.py 调 --replay-step 测试 → 失败 → run.py 再调 LLM 修复。循环控制在 run.py，LLM 只是被动的。

AI IDE 的能力：读 evidence → 生成脚本 → **自己调 --replay-step 测试** → 读 traceback → **自己修复** → 再测 → 直到通过。循环控制在 AI IDE，它是主动的。

### 2. 控制方案演进

#### 方案 1：文件契约协议（轮询式）
run.py 写 aiide_request.json → AI IDE 轮询磁盘发现任务 → 执行 → 写 aiide_result.json → run.py 轮询读到结果。

问题：AI IDE 不会自动轮询磁盘，需要人手动触发。

#### 方案 2：断点式
run.py 完全退出 → 用户手动让 AI IDE 执行 → 用户手动 resume run.py。

问题：每步都要人介入，不够自动化。

#### 方案 3：JoyCode Skill
把 codegen 流程做成 JoyCode Skill，用户说"启动"即可触发。

问题：JoyCode 是 Electron 应用，没有 CLI/headless 模式，无法被脚本控制。

#### 方案 4（最终方案）：Claude Code CLI
Claude Code 是终端工具，有完整的 CLI，支持 `claude -p` 非交互模式。run.py 可以直接用 subprocess 调用 Claude Code，Claude Code 自主完成 agentic 循环。

### 3. Claude Code CLI 关键参数

```bash
claude -p "query"                          # 非交互模式，执行完退出
claude -p --max-turns 20 "query"           # 限制 agentic 循环轮次
claude -p --model mimo-v2.5-pro "query"    # 指定模型
claude -p --output-format json "query"     # JSON 格式输出
claude -p --system-prompt-file rules.md    # 注入 system prompt
claude -p --allowedTools "Bash(python *)" Read Edit  # 自动批准的工具
```

### 4. MiMo 模型 API 配置

Claude Code 可以通过 Anthropic 兼容接口调用第三方模型。

**MiMo（小米）正确配置：**
```
ANTHROPIC_BASE_URL=https://token-plan-cn.xiaomimimo.com/anthropic
ANTHROPIC_API_KEY=tp-xxx（套餐 key，tp- 开头）
--model mimo-v2.5-pro
```

**踩坑：**
- `api.xiaomimimo.com/anthropic` 是标准 API，`tp-` 套餐 key 应该用 `token-plan-cn.xiaomimimo.com/anthropic`
- 模型名必须小写 `mimo-v2.5-pro`，大写 `MiMo-V2.5-Pro` 报 400 Param Incorrect
- DeepSeek 代理 `api.deepseek.com/anthropic` 也可用，模型名 `deepseek-v4-pro`

### 5. 工作区结构

Claude Code 的工作区需要：
```
claude_test_tool/
├── CLAUDE.md                 ← 项目规则（Claude Code 自动读取）
├── synth_system.md           ← 固化脚本规则 checkList
├── .env                      ← API 配置
├── artifacts/
│   └── <flow_id>/
│       ├── subtasks/T01/evidence.json
│       ├── codegen_sandbox/T01/
│       └── ...
└── docs/探索经验/             ← 踩坑文档
```

CLAUDE.md 内容：角色定义 + 隔离规则 + 生成流程（读 evidence → 按规则生成脚本 → 测试 → 修复迭代）

### 6. 验证结果

- Claude Code 成功读取 T01 evidence.json
- 准确分析出 5 步操作（输入账号密码、验证码重试3次、等待加载、确认成功）
- 自动识别了"验证码重试模式"——这恰好是 synth_system.md 中的规则之一
- MiMo 模型响应时间约 6 秒，成本约 $0.14/次

## 结论

**Claude Code CLI 是 AI IDE codegen 后端的最佳载体。**

理由：
1. 有 CLI，可被 subprocess 调用，不需要人触发
2. 支持 agentic 循环（--max-turns），可自主测试+修复
3. 自动读取 CLAUDE.md 作为项目规则
4. 支持第三方模型（MiMo、DeepSeek 等），成本可控
5. 比 JoyCode Skill 方案更简单——不需要文件轮询、不需要手动触发

## 待解决

1. **验证问题**：Claude Code 生成脚本后如何验证？
   - `--replay-step` 需要主项目的 Python 环境（playwright、replayer_subprocess.py 等）
   - claude_test_tool 工作区没有这些依赖
   - 两种路径：A) 用 --add-dir 指向主项目环境；B) Claude Code 自己写 runner 脚本直接调 Playwright
   
2. **run.py 集成**：需要在 codegen 阶段加一个分支，用 subprocess 调 Claude Code 替代现有 LLM 循环

3. **run.py 与 Claude Code 的结果传递**：Claude Code -p 模式的输出如何解析回 run.py（JSON 格式 vs 纯文本 vs 脚本文件路径）