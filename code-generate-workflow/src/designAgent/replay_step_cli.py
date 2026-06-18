"""
designAgent.replay_step_cli · 瘦 CLI：只跑固化脚本回放
=======================================================

为什么单独存在
---------------
codegen 子代理需要"写完脚本 → 跑一遍验证"。原本的入口是
    python -m src.designAgent.run --replay-step <flow_id> <subtask_id> [iter]
但 `run.py` 顶层硬 import 了 browser_use.BrowserSession（为规避 Windows
段错误而提到顶层），导致子代理沙盒虽然只想跑 Playwright，却被强制要求
装 browser-use 整套依赖。

本模块把 `_replay_step` 的语义抽出来，import 链只到 codegen.replayer +
config_loader + schemas + 标准库——零 browser_use、零 LLM、零 anthropic SDK。

用法
----
    python -m src.designAgent.replay_step_cli <flow_id> <subtask_id> [iteration]

行为与 `run.py --replay-step` 等价：
- 不修改 state.json
- 优先找 codegen_sandbox/<T>/step_iter_<N>.py
- 没有则回退到 flows/steps/<NN>_*.py
- 用 config.yaml 拿凭据（resolve_credentials），plan.json 兜底 start_url
- 子进程跑 Playwright，打印 ReplayReport 摘要 JSON
- 脚本抛异常 → 进程返回码 1
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

# 项目根注入 sys.path：让 designAgent.* 可被作为顶层包导入
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent  # code-generate-workflow/
sys.path.insert(0, str(_PROJECT_ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(_PROJECT_ROOT / ".env")

# 注意：以下 import 全程不触碰 browser_use / LLM
from designAgent.codegen.replayer import replay_in_sandbox  # noqa: E402

_ARTIFACTS_ROOT = _PROJECT_ROOT / "src" / "designAgent" / "artifacts"


async def _run(flow_id: str, subtask_id: str, iteration: int) -> int:
    flow_dir = _ARTIFACTS_ROOT / flow_id
    if not flow_dir.exists():
        print(f"[error] flow 目录不存在: {flow_dir}")
        return 2

    sandbox_root = flow_dir / "codegen_sandbox" / subtask_id
    step_file: Path | None = sandbox_root / f"step_iter_{iteration}.py"
    if not step_file.exists():
        # 回退：flows/steps/<NN>_*.py
        steps_dir = flow_dir / "flows" / "steps"
        step_file = None
        try:
            ordinal = int(subtask_id[1:])  # T01 → 1
        except (ValueError, IndexError):
            ordinal = -1
        if ordinal > 0 and steps_dir.exists():
            for c in sorted(steps_dir.glob("*.py")):
                if c.name.startswith(f"{ordinal:02d}_"):
                    step_file = c
                    break
        if step_file is None:
            print(f"[error] 找不到脚本: {sandbox_root / f'step_iter_{iteration}.py'}")
            print(f"        也没有对应的 flows/steps/{ordinal:02d}_*.py")
            return 2

    # 读 config 拿 start_url + 凭据；失败不致命
    start_url: str | None = None
    replay_env: dict[str, str] = {}
    config_yaml = flow_dir / "config.yaml"
    if config_yaml.exists():
        try:
            from designAgent.config_loader import load_config, resolve_credentials  # noqa: PLC0415
            cfg = load_config(config_yaml)
            start_url = cfg.start_url
            creds = resolve_credentials(cfg)
            if creds:
                replay_env = dict(creds)
        except Exception as ex:
            print(f"[warn] 读取 config.yaml 失败: {ex}")

    # plan.json 兜底 start_url
    if not start_url:
        plan_path = flow_dir / "plan.json"
        if plan_path.exists():
            try:
                plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
                start_url = plan_data.get("start_url")
            except Exception:
                pass

    screenshot_out = sandbox_root / f"replay_step_{iteration}.png"
    storage_out = sandbox_root / f"storage_step_{iteration}.json"

    print(f"[replay-step] flow={flow_id}  subtask={subtask_id}  iter={iteration}")
    print(f"[replay-step] script={step_file}")
    print(f"[replay-step] start_url={start_url}")

    report = await replay_in_sandbox(
        subtask_id=subtask_id,
        iteration=iteration,
        step_file=step_file,
        env=replay_env,
        start_url=start_url,
        storage_state_in=None,
        storage_state_out=storage_out,
        final_screenshot_path=screenshot_out,
        headless=False,
        page_run_timeout=180.0,
    )

    result = {
        "run_succeeded": report.run_succeeded,
        "final_url": report.final_url,
        "final_title": report.final_title,
        "duration_seconds": round(report.duration_seconds, 1),
        "traceback": report.traceback,
        "step_file": str(step_file),
        "screenshot": str(screenshot_out) if screenshot_out.exists() else None,
        "storage_state": str(storage_out) if storage_out.exists() else None,
    }

    # 写结果文件，供 ClaudeCode 直接读取（不依赖 Bash 返回值）
    result_file = sandbox_root / "replay_result.json"
    result_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n[replay-step] 结果:")
    print(json.dumps(result, ensure_ascii=False, indent=2))

    return 0 if report.run_succeeded else 1


def _cli() -> None:
    if sys.platform.startswith("win") and hasattr(asyncio, "WindowsProactorEventLoopPolicy"):
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

    args = sys.argv[1:]
    if len(args) < 2:
        print("用法：python -m src.designAgent.replay_step_cli <flow_id> <subtask_id> [iteration]")
        sys.exit(2)

    flow_id = args[0]
    subtask_id = args[1]
    try:
        iteration = int(args[2]) if len(args) > 2 else 1
    except ValueError:
        print(f"[error] iteration 必须是整数，收到: {args[2]!r}")
        sys.exit(2)

    rc = asyncio.run(_run(flow_id, subtask_id, iteration))
    sys.exit(rc)


if __name__ == "__main__":
    _cli()
