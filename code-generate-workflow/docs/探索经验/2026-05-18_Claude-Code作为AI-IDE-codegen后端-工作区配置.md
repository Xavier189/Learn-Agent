# Claude Code 作为 AI IDE codegen 后端 — 工作区配置完整记录

> 日期：2026-05-18
> 前置文档：`2026-05-15_Claude-Code作为AI-IDE-codegen后端.md`

## 1. 背景

在上一篇文档中确立了 Claude Code CLI 作为 codegen 后端的方案，本篇记录工作区搭建、启动脚本调试、代理配置的完整过程。

## 2. 启动脚本演进

### 2.1 初始版本（run-claude-codegen.ps1）

```powershell
$env:ANTHROPIC_BASE_URL = "https://token-plan-cn.xiaomimimo.com/anthropic"
$env:ANTHROPIC_MODEL = "mimo-v2.5-pro"
$env:ANTHROPIC_API_KEY = "tp-xxx"

claude -p --model mimo-v2.5-pro --max-turns 20 ($args -join ' ')
```

### 2.2 遇到的问题及修复

| 问题 | 原因 | 修复 |
|------|------|------|
| "需要授权写入 artifacts 目录" | `-p` 非交互模式无法交互批准权限 | 添加 `--allowedTools` 或 `--permission-mode bypassPermissions` |
| "Input must be provided either through stdin or as a prompt argument" | `--allowedTools` 把后面的 prompt 吞了 | 用 `$query = $args -join ' '` 变量拼接，prompt 紧接 `-p` |
| 看不到输出 | `claude -p` 默认执行完才输出结果，中间过程静默 | `--output-format stream-json --verbose` 实时输出 |
| stream-json 影响其他工作区 | `--verbose` 改变了输出格式 | 去掉 stream-json，接受 -p 模式中间不可见 |
| "Error: stream-json requires --verbose" | Claude Code 的硬性要求 | 必须同时使用 |
| 20 轮不够 | 3 个子任务 + 测试 + 修复迭代超出 20 轮 | 改为 `--max-turns 40` |
| MiMo 额度用完 | 套餐 key 额度耗尽 | 等额度恢复或换模型 |

### 2.3 最终版本

```powershell
$env:ANTHROPIC_BASE_URL = "https://token-plan-cn.xiaomimimo.com/anthropic"
$env:ANTHROPIC_API_KEY = "tp-xxx"

$query = $args -join ' '
claude -p "@codegen $query" --max-turns 40 --permission-mode bypassPermissions
```

关键改动：
- `$query` 变量拼接确保 prompt 作为单一字符串传入
- `@codegen` 触发自定义子代理，模型和权限由代理定义文件控制
- `--permission-mode bypassPermissions` 跳过所有权限确认
- `--max-turns 40` 给足够的轮次

## 3. 自定义子代理配置

### 3.1 代理定义文件

路径：`.claude/agents/codegen.md`

```markdown
---
name: codegen
description: designAgent 固化脚本生成器 — 读取 evidence.json，按规则生成 Playwright 脚本并测试迭代
model: mimo-v2.5-pro
allowed-tools: Bash, Read, Edit, Write, Glob, Grep
permission-mode: bypassPermissions
---

# 角色
你是 designAgent 的 codegen 后端。...

# 截图工具
项目已配置 Playwright MCP 截图工具。测试脚本失败时，可以用截图工具查看实际页面状态，辅助定位问题。

# 隔离规则（硬约束）
...

# 生成流程
...
```

### 3.2 关键发现

- YAML 中的 `permission-mode: bypassPermissions` **不生效**，必须在 CLI 参数中显式指定 `--permission-mode bypassPermissions`
- YAML 中的 `model` 生效，`@codegen` 触发时自动使用定义的模型
- `allowed-tools` 控制代理可用的工具范围

### 3.3 与 CLAUDE.md 的关系

| 文件 | 触发方式 | 作用 |
|------|----------|------|
| CLAUDE.md | 自动读取，所有会话生效 | 项目级公共规则（隔离规则、环境变量、测试命令） |
| .claude/agents/codegen.md | `@codegen` 触发 | 专用代理（模型、权限、角色、生成流程） |

两者叠加，不冲突。

## 4. MiMo API 端点测试

### 4.1 tp- 套餐 key 兼容性

| 端点 | 协议 | tp- key | 文本 | Vision |
|------|------|---------|------|--------|
| `api.xiaomimimo.com/v1` | OpenAI | 401 拒绝 | - | - |
| `token-plan-cn.xiaomimimo.com/anthropic` | Anthropic | 成功 | 成功 | 不适用 |
| `token-plan-cn.xiaomimimo.com/v1` | OpenAI | 成功 | 成功 | **404 不支持 vision** |

**结论：tp- 套餐 key 的 MiMo 模型不支持图片识别（vision）。**

### 4.2 验证码 VLM 配置

`.env` 中的 `DASHSCOPE_*` 配置服务于 `captcha.py` 的验证码识别（VLM），与 Claude Code 的 `ANTHROPIC_*` 是并行关系：

- `DASHSCOPE_*` → designAgent 的 Python 代码（captcha VLM、browser-use）
- `ANTHROPIC_*` → Claude Code CLI

豆包额度用完（429 AccountQuotaExceeded，5月22日重置），临时切换到通义 qwen3.6-plus。

## 5. claude -p 模式输出可见性

`claude -p`（--print）模式的设计：
- **默认行为**：执行完所有 agentic 循环后，才一次性输出最终结果
- 中间过程（读文件、执行命令、开浏览器等）全部静默
- 这是设计如此，不是 bug

| 方案 | 效果 | 问题 |
|------|------|------|
| 默认 text | 中间不可见，最后出结果 | 无法观察过程 |
| `--output-format stream-json --verbose` | 实时 JSON 流输出 | JSON 不易读，影响其他工作区 |
| 交互模式（去掉 -p） | 实时看到每步 | 需要手动操作 |

**当前策略**：用 `-p` 模式接受中间不可见，需要观察过程时用交互模式。

## 6. 工作区文件架构

```
claude_test_tool/
├── .claude/agents/codegen.md   ← 代理定义（模型+权限+系统提示词+规则）
├── .vscode/                    ← VSCode 环境变量配置（保留）
├── CLAUDE.md                   ← 项目级规则（精简版，自动读取）
├── synth_system.md             ← 规则 checkList
├── .env                        ← API 配置（DASHSCOPE_* 给 VLM，ANTHROPIC_* 给 Claude Code）
├── run-claude-codegen.ps1      ← 启动脚本
├── artifacts/                  ← evidence + 生成脚本
├── src/designAgent/            ← 运行代码（replay、captcha 等）
└── .venv312/                   ← Python 环境
```

### 清理掉的不需要文件

- `docs/探索经验/` — Claude Code 工作区不需要
- `bash.exe.stackdump` — 崩溃日志
- `captcha.png` — 残留截图
- `start-claude.bat` / `run-claude-codegen.bat` — 旧脚本（.bat 中文参数传递有问题）
- `src/designAgent/artifacts/` — 4月旧数据
- `src/designAgent/config/` — codegen 不需要 yaml 配置

## 7. 使用方式

### 7.1 脚本模式（自动化）

```powershell
cd "D:\Workspace\Projects\Test\claude_test_tool"
.\run-claude-codegen.ps1 "读取 evidence.json，按 synth_system.md 规则生成 Playwright 固化脚本并测试"
```

### 7.2 交互模式（手动测试）

```powershell
cd "D:\Workspace\Projects\Test\claude_test_tool"
$env:ANTHROPIC_BASE_URL = "https://token-plan-cn.xiaomimimo.com/anthropic"
$env:ANTHROPIC_API_KEY = "tp-xxx"
claude --model mimo-v2.5-pro --permission-mode bypassPermissions --max-turns 40
```

进入后输入：
```
@codegen 读取 evidence.json，按 synth_system.md 规则生成 Playwright 固化脚本并测试
```

## 8. 文件编码踩坑

多次出现中文乱码（UTF-8 BOM、换行符、PowerShell 写入等问题），解决方案：
- 用 Python 脚本写文件，指定 `encoding='utf-8'` 和 `newline='\n'`
- 避免用 PowerShell 的 here-string（`@"..."@`）和 `Set-Content` 写中文
- `.bat` 脚本中 `%` 转义复杂，中文参数传递不可靠，**PowerShell 环境下用 `.ps1` 脚本更可靠**