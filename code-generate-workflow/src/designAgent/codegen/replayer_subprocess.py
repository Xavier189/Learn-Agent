"""
designAgent.codegen.replayer_subprocess · 子进程隔离版沙箱回放
===========================================================

由主进程通过 subprocess 启动，完成后写入结果 JSON 文件。
主进程负责：
  1. 准备参数并写入临时 JSON 文件
  2. 启动本脚本作为子进程
  3. 监控超时并强制杀掉子进程树
  4. 从结果文件读取 ReplayReport

这样做是为了解决 Windows 上 browser.close() 卡死导致进程残留的问题。
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
import traceback
from pathlib import Path


def _ensure_project_root_on_syspath() -> None:
    """让 step 文件里的 import 能在沙箱里跑通。"""
    project_root = Path(__file__).resolve().parent.parent.parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))


def _load_run_function(step_file: Path):
    """动态 import 一个 step 文件并返回其 run 函数。"""
    _ensure_project_root_on_syspath()
    spec = importlib.util.spec_from_file_location(
        f"_synth_step_{step_file.stem}", step_file
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法 load step 文件: {step_file}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    fn = getattr(mod, "run", None)
    if fn is None:
        raise RuntimeError(f"step 文件缺少 async def run: {step_file}")
    return fn


def _get_system_chrome_executable() -> str | None:
    """返回系统 Chrome 路径。"""
    if os.name != 'nt':
        return None
    candidates = [
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
        os.path.expandvars(r'%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe'),
    ]
    for p in candidates:
        if Path(p).exists():
            return p
    return None


def _kill_orphan_replayers() -> None:
    """杀掉上一轮残留的 replayer_subprocess.py 子进程（不杀当前进程和其他 Python）。"""
    import subprocess as _subprocess  # noqa: PLC0415
    current_pid = os.getpid()
    try:
        result = _subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq python.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=5
        )
        for line in result.stdout.strip().splitlines():
            parts = line.strip('"').split('","')
            if len(parts) < 2:
                continue
            try:
                pid = int(parts[1])
            except ValueError:
                continue
            if pid == current_pid:
                continue
            # 检查命令行是否包含 replayer_subprocess
            try:
                wmi = _subprocess.run(
                    ["wmic", "process", "where", f"ProcessId={pid}", "get", "CommandLine", "/FORMAT:LIST"],
                    capture_output=True, text=True, timeout=5
                )
                if "replayer_subprocess" in wmi.stdout.lower():
                    os.kill(pid, 9)
                    print(f"[replayer] killed orphan replayer pid={pid}", file=sys.stderr)
            except Exception:
                pass
    except Exception:
        pass


async def _run_sandbox(params: dict) -> dict:
    """在沙箱里跑 step 脚本，返回可序列化的结果字典。"""
    from playwright.async_api import async_playwright  # noqa: PLC0415
    import asyncio  # noqa: PLC0415

    subtask_id = params["subtask_id"]
    iteration = params["iteration"]
    step_file = Path(params["step_file"])
    env = params["env"]
    start_url = params.get("start_url")
    storage_state_in = Path(params["storage_state_in"]) if params.get("storage_state_in") else None
    storage_state_out = Path(params["storage_state_out"])
    final_screenshot_path = Path(params["final_screenshot_path"])
    headless = params.get("headless", True)
    viewport = params.get("viewport") or {"width": 1280, "height": 800}
    page_run_timeout = params.get("page_run_timeout", 90.0)

    final_screenshot_path.parent.mkdir(parents=True, exist_ok=True)
    storage_state_out.parent.mkdir(parents=True, exist_ok=True)

    started = time.time()

    # 切换 CWD 到沙箱目录，让脚本的相对路径（captcha.png 等）写到沙箱里
    sandbox_root = storage_state_out.parent
    sandbox_root.mkdir(parents=True, exist_ok=True)
    os.chdir(sandbox_root)

    # 清理上一轮的孤儿 replayer 进程（Bash 超时杀外层但内层残留）
    _kill_orphan_replayers()

    # 清理上一轮的临时截图
    for old_file in sandbox_root.glob("replay_iter_*.png"):
        old_file.unlink(missing_ok=True)
    for old_file in sandbox_root.glob("captcha*.png"):
        old_file.unlink(missing_ok=True)

    tb_str: str | None = None
    run_succeeded = False
    final_url = ""
    final_title = ""

    # 加载 step 文件
    try:
        run_fn = _load_run_function(step_file)
    except Exception as e:
        return {
            "subtask_id": subtask_id,
            "iteration": iteration,
            "step_file": str(step_file),
            "run_succeeded": False,
            "traceback": f"load step file failed: {type(e).__name__}: {e}\n{traceback.format_exc()}",
            "final_url": "",
            "final_title": "",
            "final_screenshot_path": None,
            "storage_state_path": None,
            "duration_seconds": time.time() - started,
        }

    # 配置启动参数
    _launch_kwargs: dict = {
        'headless': headless,
        'args': ['--use-fake-ui-for-media-stream', '--autoplay-policy=no-user-gesture-required'],
    }
    system_chrome = _get_system_chrome_executable()
    if system_chrome:
        _launch_kwargs['executable_path'] = system_chrome

    async with async_playwright() as p:
        browser = await p.chromium.launch(**_launch_kwargs)

        context_kwargs: dict = {
            "viewport": viewport,
            "permissions": ["clipboard-read", "clipboard-write", "notifications"],
        }
        if storage_state_in and storage_state_in.exists():
            context_kwargs["storage_state"] = str(storage_state_in)
        context = await browser.new_context(**context_kwargs)
        page = await context.new_page()

        # 起始页导航
        if start_url:
            try:
                await page.goto(start_url, wait_until="domcontentloaded", timeout=30_000)
            except Exception as e:
                tb_str = (
                    f"initial page.goto({start_url}) failed: "
                    f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
                )

        # 执行脚本
        if tb_str is None:
            try:
                await asyncio.wait_for(run_fn(page, env), timeout=page_run_timeout)
                run_succeeded = True
            except Exception as e:
                tb_str = (
                    f"step run() raised: {type(e).__name__}: {e}\n{traceback.format_exc()}"
                )

        # 采集末态
        try:
            final_url = page.url or ""
        except Exception:
            final_url = ""
        try:
            final_title = await page.title()
        except Exception:
            final_title = ""
        try:
            await page.screenshot(path=str(final_screenshot_path), full_page=False)
        except Exception:
            pass

        # 保存 storage_state（cookies + localStorage）
        try:
            await context.storage_state(path=str(storage_state_out))
        except Exception:
            pass

        # 额外保存 sessionStorage（storage_state 不捕获）
        try:
            ss_data = await page.evaluate("() => Object.entries(sessionStorage)")
            ss_path = storage_state_out.parent / f"sessionStorage_{storage_state_out.stem.replace('storage_', '')}.json"
            import json as _json
            ss_path.write_text(_json.dumps(dict(ss_data), ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

        # 关闭资源 —— 带超时保护，防止 browser.close() 卡死导致子进程无法退出
        async def _close_with_timeout(coro, name: str, timeout: float = 8.0):
            try:
                await asyncio.wait_for(coro, timeout=timeout)
            except asyncio.TimeoutError:
                print(f"[replayer_subprocess] {name} timeout after {timeout}s, abandoning", file=sys.stderr)
            except Exception:
                pass

        await _close_with_timeout(context.close(), "context.close()")
        await _close_with_timeout(browser.close(), "browser.close()")

    return {
        "subtask_id": subtask_id,
        "iteration": iteration,
        "step_file": str(step_file),
        "run_succeeded": run_succeeded,
        "traceback": tb_str,
        "final_url": final_url,
        "final_title": final_title,
        "final_screenshot_path": str(final_screenshot_path) if final_screenshot_path.exists() else None,
        "storage_state_path": str(storage_state_out) if storage_state_out.exists() else None,
        "duration_seconds": time.time() - started,
    }


def main():
    """CLI 入口：python src/designAgent/codegen/replayer_subprocess.py <params.json> <result.json>"""
    if len(sys.argv) < 3:
        print("Usage: python replayer_subprocess.py <params.json> <result.json>", file=sys.stderr)
        sys.exit(1)

    params_path = Path(sys.argv[1])
    result_path = Path(sys.argv[2])

    # 读取参数
    with open(params_path, 'r', encoding='utf-8') as f:
        params = json.load(f)

    # 运行沙箱（带异常保护，确保结果文件始终写入）
    import asyncio
    try:
        result = asyncio.run(_run_sandbox(params))
    except Exception as e:
        # 发生致命错误时返回失败结果
        result = {
            "subtask_id": params.get("subtask_id", "unknown"),
            "iteration": params.get("iteration", 0),
            "step_file": str(Path(params.get("step_file", "unknown.py"))),
            "run_succeeded": False,
            "traceback": f"fatal error in subprocess: {type(e).__name__}: {e}\n{traceback.format_exc()}",
            "final_url": "",
            "final_title": "",
            "final_screenshot_path": None,
            "storage_state_path": None,
            "duration_seconds": 0.0,
        }

    # 写入结果（即使发生异常也要写入，让主进程能读取）
    result_path.parent.mkdir(parents=True, exist_ok=True)
    with open(result_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    # 清理参数文件
    try:
        params_path.unlink()
    except Exception:
        pass

    sys.exit(0 if result.get("run_succeeded") else 1)


if __name__ == "__main__":
    main()