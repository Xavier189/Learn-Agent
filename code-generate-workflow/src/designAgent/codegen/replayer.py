"""
designAgent.codegen.replayer · 在独立子进程沙箱里跑合成出来的 step 脚本
=======================================================================

设计要点：
  - 每次回放都通过子进程启动，主进程只负责准备参数、监控超时、清理进程树
  - 子进程写入结果 JSON，主进程读取并返回 ReplayReport
  - 这样做是为了解决 Windows 上 browser.close() 卡死导致主进程也被卡住的问题
  - 入参 storage_state_in 用于继承上一个 subtask 的登录态（cookies / localStorage）
  - 出参 storage_state_out 把这次回放结束后的 state dump 出来，给下一个 subtask 用
  - 不依赖 browser-use；只用纯 Playwright，确保固化脚本是真正可移植的
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
import traceback
import uuid
from pathlib import Path

from ..schemas import ReplayReport


def _ensure_project_root_on_syspath() -> None:
    """让 step 文件里的 `from src.designAgent.tools.captcha import solve_captcha`
    之类的 import 能在沙箱里跑通：把项目根注入 sys.path。"""
    project_root = Path(__file__).resolve().parent.parent.parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))


async def replay_in_sandbox(
    *,
    subtask_id: str,
    iteration: int,
    step_file: Path,
    env: dict[str, str],
    start_url: str | None,
    storage_state_in: Path | None,
    storage_state_out: Path,
    final_screenshot_path: Path,
    headless: bool = True,
    viewport: dict | None = None,
    page_run_timeout: float = 180.0,
    subprocess_timeout: float = 600.0,
) -> ReplayReport:
    """通过子进程在独立沙箱里跑 step_file.run(page, env)。

    Windows 上 browser.close() 可能卡死，所以用子进程隔离：
      - 主进程启动子进程跑 Playwright
      - 超时后强制杀掉子进程树（包括 Chrome 进程）
      - 子进程退出后读取结果 JSON

    Returns
    -------
    ReplayReport：包含脚本是否跑通、final_url/title/screenshot、storage_state 等
    """
    started = time.time()
    viewport = viewport or {"width": 1280, "height": 800}

    final_screenshot_path.parent.mkdir(parents=True, exist_ok=True)
    storage_state_out.parent.mkdir(parents=True, exist_ok=True)

    sandbox_root = storage_state_out.parent
    request_id = f"{subtask_id}_iter{iteration}_{uuid.uuid4().hex[:8]}"

    params_path = sandbox_root / f"_replay_params_{request_id}.json"
    result_path = sandbox_root / f"_replay_result_{request_id}.json"

    # 准备参数
    params = {
        "subtask_id": subtask_id,
        "iteration": iteration,
        "step_file": str(step_file),
        "env": env,
        "start_url": start_url,
        "storage_state_in": str(storage_state_in) if storage_state_in else None,
        "storage_state_out": str(storage_state_out),
        "final_screenshot_path": str(final_screenshot_path),
        "headless": headless,
        "viewport": viewport,
        "page_run_timeout": page_run_timeout,
    }

    with open(params_path, "w", encoding="utf-8") as f:
        json.dump(params, f, ensure_ascii=False, indent=2)

    # 启动子进程
    # 使用文件路径直接运行，避免触发 codegen/__init__.py 的导入链
    # （__init__.py 会拉取 flow_writer/schemas 等，可能因环境问题失败）
    python_exe = sys.executable
    script_path = Path(__file__).parent / "replayer_subprocess.py"
    cmd = [python_exe, str(script_path), str(params_path), str(result_path)]

    env_vars = os.environ.copy()
    _ensure_project_root_on_syspath()

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        env=env_vars,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    # 等待子进程完成，带超时
    try:
        returncode = await asyncio.wait_for(
            _wait_and_cleanup(proc, result_path, params_path),
            timeout=subprocess_timeout,
        )
    except asyncio.TimeoutError:
        # 超时：杀掉子进程树
        _kill_process_tree(proc.pid)
        try:
            proc.kill()
            await proc.wait()
        except Exception:
            pass

        # 清理临时文件
        for p in (params_path, result_path):
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass

        return ReplayReport(
            subtask_id=subtask_id,
            iteration=iteration,
            step_file=step_file,
            run_succeeded=False,
            traceback=f"subprocess timeout after {subprocess_timeout}s (browser.close() hang?)",
            duration_seconds=time.time() - started,
        )

    # 子进程正常退出，读取结果
    if result_path.exists():
        try:
            with open(result_path, "r", encoding="utf-8") as f:
                result_data = json.load(f)
        except Exception as e:
            return ReplayReport(
                subtask_id=subtask_id,
                iteration=iteration,
                step_file=step_file,
                run_succeeded=False,
                traceback=f"failed to read result JSON: {type(e).__name__}: {e}",
                duration_seconds=time.time() - started,
            )

        # 清理临时文件
        for p in (params_path, result_path):
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass

        # 转换 Path 字段
        for key in ("final_screenshot_path", "storage_state_path"):
            if result_data.get(key):
                result_data[key] = Path(result_data[key])
            else:
                result_data[key] = None
        result_data["step_file"] = Path(result_data["step_file"])

        return ReplayReport(**result_data)
    else:
        # 结果文件不存在
        for p in (params_path, result_path):
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass

        return ReplayReport(
            subtask_id=subtask_id,
            iteration=iteration,
            step_file=step_file,
            run_succeeded=False,
            traceback=f"subprocess exited with code {returncode}, but result file not found",
            duration_seconds=time.time() - started,
        )


async def _wait_and_cleanup(
    proc: asyncio.subprocess.Process,
    result_path: Path,
    params_path: Path,
) -> int:
    """等待子进程完成，返回 returncode。"""
    # asyncio 中使用 communicate() 同时读取 stdout/stderr 并等待退出
    try:
        stdout, stderr = await proc.communicate()
        if stdout:
            text = stdout.decode("utf-8", errors="ignore")[:500]
            if text.strip():
                print(f"[replayer subprocess stdout] {text}")
        if stderr:
            text = stderr.decode("utf-8", errors="ignore")[:500]
            if text.strip():
                print(f"[replayer subprocess stderr] {text}")
    except Exception:
        # 如果 communicate 失败，回退到 wait()
        await proc.wait()

    return proc.returncode if proc.returncode is not None else -1


def _kill_process_tree(pid: int) -> None:
    """杀掉进程树（Windows 用 taskkill /T /F /PID，Unix 用 kill -9 -pgid）。"""
    if os.name == 'nt':
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except Exception as e:
            print(f"[replayer] taskkill failed: {e}")
    else:
        try:
            os.killpg(os.getpgid(pid), 9)
        except Exception:
            try:
                os.kill(pid, 9)
            except Exception as e:
                print(f"[replayer] kill failed: {e}")


# 检查 playwright 是否可用 —— 用于在 run.py 启动时尽早提示
def is_playwright_available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False