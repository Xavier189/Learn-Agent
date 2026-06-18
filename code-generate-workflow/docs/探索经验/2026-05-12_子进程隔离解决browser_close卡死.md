# 子进程隔离解决 browser.close() 卡死问题

## 日期
2026-05-12

## 问题背景

- Windows 上 `browser.close()` 可能卡死，导致固化脚本跑完后浏览器进程残留
- 原 `replayer.py` 在主进程中直接执行 Playwright，一旦 `browser.close()` 卡住，主进程也被阻塞
- 需要手动杀后台 Chrome 进程

## 解决方案：子进程隔离

### 核心思路
将 Playwright 沙箱回放放到独立子进程中执行，主进程只负责：
1. 准备参数并写入临时 JSON
2. 启动子进程
3. 监控超时
4. 超时后强制杀掉子进程树
5. 从结果文件读取 ReplayReport

### 新增文件

#### `src/designAgent/codegen/replayer_subprocess.py`
- 独立的子进程脚本，CLI 入口接收参数文件和结果文件路径
- 内部执行完整的沙箱回放逻辑（加载 step 文件 → 启动浏览器 → 执行脚本 → 截图 → 保存 state → 关闭浏览器）
- 为 `context.close()` / `browser.close()` 添加 8 秒超时保护（`_close_with_timeout`），避免卡死导致结果丢失
- 异常保护：即使内部崩溃也会写入失败结果 JSON

### 修改文件

#### `src/designAgent/codegen/replayer.py`
- `replay_in_sandbox()` 改为通过 `asyncio.create_subprocess_exec` 启动子进程
- 新增 `subprocess_timeout` 参数（默认 300 秒）
- 新增 `_kill_process_tree()`：
  - Windows: `taskkill /T /F /PID <pid>` 杀整棵树
  - Unix: `killpg` 或 `kill -9`
- 超时后清理临时文件，返回带错误信息的 `ReplayReport`
- 使用文件路径直接运行子进程脚本，避免触发 `codegen/__init__.py` 的导入链

### 三层超时机制

| 层级 | 超时时间 | 作用范围 | 触发后行为 |
|------|---------|---------|-----------|
| `page_run_timeout` | 180s (run.py 传入) | step 脚本内部页面操作 | 子进程内抛 TimeoutError，继续关闭流程 |
| `_close_with_timeout` | 8s | `context.close()` / `browser.close()` | 子进程内放弃关闭，带着结果正常退出 |
| `subprocess_timeout` | 300s | 整个子进程生命周期 | 主进程杀进程树，返回 timeout 错误 |

### 执行顺序

```
replay_in_sandbox() 主进程
    ├── 写入参数 JSON
    ├── 启动子进程 (replayer_subprocess.py)
    │       ├── 加载 step 文件
    │       ├── 启动浏览器
    │       ├── 执行脚本 (page_run_timeout=180s)
    │       ├── 截图 + 保存 storage_state
    │       ├── browser.close() (最多8s)
    │       └── 写入结果 JSON
    ├── 等待子进程 (subprocess_timeout=300s)
    ├── 读取结果 JSON
    └── 返回 ReplayReport

judge_replay(report=report)  ← 验证环节（不受影响）
```

## 边界情况处理

1. **browser.close() 卡死**：子进程 8 秒后放弃关闭，带着执行结果正常退出，验证环节能拿到截图和 URL
2. **脚本执行卡住**：180 秒后触发 page_run_timeout，继续关闭流程
3. **子进程整体卡住**：300 秒后主进程杀进程树，返回 timeout 错误
4. **子进程崩溃**：异常保护写入失败结果，主进程能读取到错误信息

## 接口兼容性

`replay_in_sandbox()` 函数签名保持向后兼容，原有调用代码（`run.py:509`）无需修改。

