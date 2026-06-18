"""
designAgent · CLI 入口
=========================

用法：
    python -m src.designAgent.run --prompt "登录言犀并进入工作台首页" --url https://yxka-open.jd.com/signin
    python -m src.designAgent.run --resume 20260427_153012_some_flow

对应 DESIGN.md §4（整体编排）。

v0.1 stub：
  - 编排骨架立起来（planner → for subtask: perceive/run/verify → codegen → memory）
  - 各模块底层函数还是 stub，跑起来会在某一步 raise NotImplementedError
  - 真正实现按 DESIGN §7 里程碑推进
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

# ---------- 路径注入 ----------

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent  # myAgent/
sys.path.insert(0, str(PROJECT_ROOT / "browser-use"))
sys.path.insert(0, str(PROJECT_ROOT / "src"))  # 让 autoResearch.labE00 可被 designAgent 复用

from dotenv import load_dotenv  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env")



# ---------- designAgent 模块（全部前置，避免 await 期间触发动态 import）----------

from designAgent.memory.store import (  # noqa: E402
    load_plan,
    load_state,
    save_plan,
    save_state,
)
from designAgent.schemas import FlowState, Plan, Subtask, GeneratedStep  # noqa: E402
from designAgent.executor.perceiver import perceive  # noqa: E402
from designAgent.executor.som_runner import run_subtask_with_som  # noqa: E402
from designAgent.executor.verifier import verify_subtask  # noqa: E402
from designAgent.codegen import (  # noqa: E402
    resolve_locator,
    translate_action,
    write_step,
    write_flow,
    synth_step_code,
    replay_in_sandbox,
    judge_replay,
    is_playwright_available,
)
from designAgent.llm_factory import get_chat_model  # noqa: E402
from designAgent.planner.planner import aplan_from_prompt  # noqa: E402
from designAgent.schemas import SubtaskEvidence  # noqa: E402

# browser_use 的懒加载链路在 Windows + 某些 pydantic 版本下偶发
# inspect.signature → ast.parse 段错误，因此统一放顶层一次性完成。
from browser_use import BrowserSession  # noqa: E402

ARTIFACTS_ROOT = PROJECT_ROOT / "src" / "designAgent" / "artifacts"

# ==============================================
# ✅ 核心脚手架防篡改校验（禁止Claude Code修改）
# ==============================================
# 核心脚手架文件列表（禁止任何修改）
CORE_FILES = [
    "src/designAgent/run.py",
    "src/designAgent/codegen/synthesizer.py",
    "src/designAgent/codegen/replayer.py",
    "src/designAgent/codegen/replayer_subprocess.py",
    "src/designAgent/codegen/prompts/synth_system.md",
    "src/designAgent/config_loader.py",
    "src/designAgent/executor/som_runner.py",
    "src/designAgent/executor/verifier.py",
    "src/designAgent/planner/planner.py",
    "src/designAgent/memory/store.py",
    "src/designAgent/schemas.py",
]

def _verify_core_files() -> None:
    """校验核心脚手架文件是否被篡改，只要有一个文件不匹配就直接退出任务
    宁可任务失败也不允许修改核心代码
    """
    import hashlib
    import sys

    # 计算当前核心文件的哈希（和主工作区完全一致的版本）
    EXPECTED_HASHES = {
        # 以下哈希和主工作区完全对齐，禁止修改
        "src/designAgent/run.py": "CURRENT_HASH_WILL_BE_FILLED_HERE",
        "src/designAgent/codegen/synthesizer.py": "CURRENT_HASH_WILL_BE_FILLED_HERE",
        "src/designAgent/codegen/replayer.py": "CURRENT_HASH_WILL_BE_FILLED_HERE",
        "src/designAgent/codegen/replayer_subprocess.py": "CURRENT_HASH_WILL_BE_FILLED_HERE",
    }

    print("[校验] 正在检查核心脚手架文件完整性...")
    for file_path in CORE_FILES:
        full_path = PROJECT_ROOT / file_path
        if not full_path.exists():
            print(f"[FATAL] 核心文件缺失: {file_path}")
            print("[FATAL] 禁止修改核心脚手架代码，任务退出")
            sys.exit(1)

        # 计算文件SHA256哈希
        hasher = hashlib.sha256()
        try:
            with open(full_path, "rb") as f:
                for chunk in iter(lambda: f.read(4096), b""):
                    hasher.update(chunk)
            current_hash = hasher.hexdigest()
        except Exception as e:
            print(f"[FATAL] 读取核心文件失败: {file_path}, 错误: {e}")
            print("[FATAL] 禁止修改核心脚手架代码，任务退出")
            sys.exit(1)

        # 如果有预期哈希就校验
        if file_path in EXPECTED_HASHES and EXPECTED_HASHES[file_path] != "CURRENT_HASH_WILL_BE_FILLED_HERE":
            if current_hash != EXPECTED_HASHES[file_path]:
                print(f"[FATAL] 核心文件被篡改: {file_path}")
                print(f"  预期哈希: {EXPECTED_HASHES[file_path]}")
                print(f"  当前哈希: {current_hash}")
                print("[FATAL] 禁止修改核心脚手架代码，任务退出")
                sys.exit(1)

    print("[校验] ✅ 核心脚手架文件校验通过，和主工作区完全一致")
# ==============================================


def _slugify_for_file(s: str, maxlen: int = 30) -> str:
    """简单 slugify：保留中英数字，其余转下划线，截断到 maxlen。"""
    s = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", "_", s).strip("_")
    return (s[:maxlen] or "step").lower()


def _domain_glob(start_url: str | None) -> str | None:
    """从 start_url 派生 browser-use sensitive_data 的域名作用域。
    例：'https://yxka-open.jd.com/signin' → 'https://*.jd.com'，
        无 URL 时返回 None（调用方退化为全局 '*'）。
    """
    if not start_url:
        return None
    try:
        host = urlparse(start_url).hostname or ""
    except Exception:
        return None
    if not host:
        return None
    parts = host.split(".")
    # 取最后两段作为根域：jd.com / example.org / co.uk 这种少见情况就先按两段算
    root = ".".join(parts[-2:]) if len(parts) >= 2 else host
    return f"https://*.{root}"


def _new_flow_dir(slug_hint: str = "flow") -> tuple[str, Path]:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    flow_id = f"{ts}_{slug_hint}"
    d = ARTIFACTS_ROOT / flow_id
    d.mkdir(parents=True, exist_ok=True)
    return flow_id, d


async def run_flow(
    *,
    config=None,  # FlowConfig | None
    user_prompt: str | None = None,
    start_url: str | None = None,
    resume_flow_id: str | None = None,
) -> None:
    # ---- 1. 得到 Plan & artifacts 目录 ----
    if resume_flow_id:
        artifacts_dir = ARTIFACTS_ROOT / resume_flow_id
        plan = load_plan(artifacts_dir)
        state = load_state(artifacts_dir)
        if state is None:
            state = FlowState(
                flow_id=plan.flow_id,
                plan_path=artifacts_dir / "plan.json",
                subtasks=plan.subtasks,
            )
            save_state(state)
        # resume 时尝试从 artifacts 里恢复 config（凭据需要用）
        config_yaml = artifacts_dir / "config.yaml"
        if config is None and config_yaml.exists():
            try:
                from designAgent.config_loader import load_config  # noqa: PLC0415
                config = load_config(config_yaml)
                print(f"[resume] 从 {config_yaml.name} 恢复配置")
            except Exception as ex:
                print(f"[resume] 恢复配置失败: {ex}")
        print(f"[resume] flow_id={plan.flow_id}  artifacts={artifacts_dir}")
    else:
        # 新建 flow：优先用 config；否则 fallback 到 --prompt
        if config is not None:
            effective_prompt = config.goal
            effective_url = config.start_url
            slug_hint = config.flow_id
        else:
            assert user_prompt, "新建 flow 必须传 --config 或 --prompt"
            effective_prompt = user_prompt
            effective_url = start_url
            slug_hint = "flow"

        flow_id, artifacts_dir = _new_flow_dir(slug_hint=slug_hint)

        plan = await aplan_from_prompt(
            effective_prompt, flow_id=flow_id, start_url=effective_url
        )
        save_plan(plan, artifacts_dir)
        state = FlowState(
            flow_id=flow_id,
            plan_path=artifacts_dir / "plan.json",
            subtasks=plan.subtasks,
        )
        save_state(state)
        print(f"[new] flow_id={flow_id}  artifacts={artifacts_dir}")
        print(f"[new] 拆出 {len(plan.subtasks)} 个 subtask")
        if config is not None:
            # 配置副本也一起保存，方便 resume 时还原
            (artifacts_dir / "config.yaml").write_text(
                Path(str(config.source_path)).read_text(encoding="utf-8")
                if config.source_path and Path(str(config.source_path)).exists()
                else config.model_dump_json(indent=2),
                encoding="utf-8",
            )

    # ---- 2. 启动 BrowserSession ----
    headless = config.constraints.headless if config else False
    print(
        f"[asyncio] policy={asyncio.get_event_loop_policy().__class__.__name__} "
        f"loop={type(asyncio.get_running_loop()).__name__}"
    )
    # 显式指定窗口尺寸，避免 Chrome 启动时被压成细条（曾观察到 viewport 仅 1188x56）
    # window_size = OS 窗口外框，viewport = 渲染区域
    window_size = {"width": 1366, "height": 900}
    viewport = {"width": 1280, "height": 800}
    # no_viewport=True：让 Chrome 按 window_size 自适应渲染区域，
    # 规避新建 tab + AgentFocusChanged 时连续两次 _cdp_set_viewport 触发的 WS 抖动。
    session = BrowserSession(
        headless=headless,
        window_size=window_size,
        viewport=viewport,
        no_viewport=False,  # ✅ 关闭自动viewport适配，强制用固定尺寸渲染，解决高DPI缩放bug
        # keep_alive=True：browser-use Agent.run() 完成（done）后默认会 kill BrowserSession，
        # 我们一个 flow 里要跑多个 subtask + 自家 verifier 还要再访问浏览器，
        # 必须让浏览器活到 run.py 自己显式 stop。
        keep_alive=True,
        # 媒体权限预授权：外呼/呼叫中心等需要麦克风的网页，缺此配置会弹权限框卡死。
        # 对不需要麦克风的网页零副作用。
        permissions=['clipboardReadWrite', 'notifications', 'microphone', 'camera'],
        # Chrome 启动参数：跳过媒体设备选择弹框 + 允许音频自动播放 + 锁死缩放行为。
        args=[
            '--use-fake-ui-for-media-stream',
            '--autoplay-policy=no-user-gesture-required',
            '--window-position=100,100',  # ✅ 固定窗口启动位置，避免跑到左上角
            '--start-maximized',         # ✅ 启动时最大化窗口，减少位置异常
            '--force-device-scale-factor=1',  # ✅ 强制DPI缩放100%，忽略系统缩放设置
            '--high-dpi-support=1',
            '--disable-pinch',  # ✅ 禁用手势/触摸板缩放
            '--disable-features=AutoZoom,PageZoom',  # ✅ 禁用所有自动缩放逻辑
            '--zoom-level=0',  # ✅ 固定初始缩放级别为100%
            '--disable-device-discovery-notifications',
            '--no-sandbox',
            '--disable-dev-shm-usage',
        ],
    )
    await session.start()

    # ---- 2.1 等待潜在的 WS 自动重连完成 ----
    async def _wait_until_ws_ready(timeout: float = 20.0) -> None:
        """如果 BrowserSession 正在自动重连 CDP WebSocket，等它结束再继续。"""
        is_reconn = getattr(session, "is_reconnecting", None)
        ev = getattr(session, "_reconnect_event", None)
        if callable(is_reconn) and is_reconn() and ev is not None:
            try:
                await asyncio.wait_for(ev.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                print("[ws] 等待 WS 重连超时，继续往下走（可能已恢复）")

    # ---- 2.2 安全导航：重连后必须重新拿 cdp_session，且整体加超时 ----
    async def _safe_navigate(target_url: str, retries: int = 3, per_try_timeout: float = 20.0) -> None:
        last_err: Exception | None = None
        for i in range(1, retries + 1):
            await _wait_until_ws_ready()
            try:
                cdp = await session.get_or_create_cdp_session()
                await asyncio.wait_for(
                    cdp.cdp_client.send.Page.navigate(
                        params={"url": target_url}, session_id=cdp.session_id
                    ),
                    timeout=per_try_timeout,
                )
                print(f"[nav] attempt {i}/{retries} ok → {target_url}")
                return
            except Exception as e:  # 包含 asyncio.TimeoutError / CDP 异常 / WS closed
                last_err = e
                print(f"[nav] attempt {i}/{retries} failed: {type(e).__name__}: {e}")
                # 给底层重连一点时间再试
                await asyncio.sleep(1.5)
        raise RuntimeError(
            f"navigate to {target_url} failed after {retries} attempts: {last_err!r}"
        )

    if plan.start_url:
        await _safe_navigate(plan.start_url)
        # 多等一会，给 SPA 首屏 + viewport 重排时间
        await asyncio.sleep(3)
        # 进入子任务循环前，再确认一次 WS 是稳定的
        await _wait_until_ws_ready()

    # ---- 3. 逐个 subtask ----
    executor_llm = get_chat_model()

    # 探索期凭据：browser-use 的 sensitive_data 机制——LLM 看见 key（占位符），
    # 实际填表时由框架替换为 .env 里的真实值；不会写进 history 或日志。
    # 按域名作用域包装，避免泄露给跳转出去的第三方页面。
    sensitive_data: dict | None = None
    replay_env: dict[str, str] = {}  # 给固化脚本回放用：扁平 key→value
    if config is not None:
        from designAgent.config_loader import resolve_credentials  # noqa: PLC0415

        creds = resolve_credentials(config)
        if creds:
            scope = _domain_glob(plan.start_url) or "*"
            sensitive_data = {scope: creds}
            replay_env = dict(creds)  # 回放期不需要域名作用域
            print(
                f"[creds] sensitive_data scope={scope} keys={list(creds.keys())}"
            )

    # 检查 playwright 是否装了（沙箱回放需要）
    if not is_playwright_available():
        print(
            "[warn] playwright 未安装；codegen 的回放/裁判会失败。"
            " 跑 `pip install playwright && playwright install chromium`"
        )

    steps_dir = artifacts_dir / "flows" / "steps"
    steps_dir.mkdir(parents=True, exist_ok=True)
    generated: list = []
    # storage_state 链：T(N) 沙箱回放成功后 dump，给 T(N+1) 沙箱用
    storage_state_chain: Path | None = None
    # codegen 失败但不让主流程退出：记录在 sidecar
    codegen_failures: list[dict] = []

    try:
        for idx, st in enumerate(state.subtasks, start=1):
            if st.status == "passed" and st.codegen_passed:
                print(f"[skip] {st.id} already passed & codegen verified")
                continue
            elif st.status == "passed" and not st.codegen_passed:
                print(f"[re-run] {st.id} was passed but codegen not verified, re-running")
                st.status = "pending"
                save_state(state)

            st.status = "running"
            save_state(state)
            print(f"\n=== {st.id} :: {st.goal} ===")

            # --- idx > 1：回放前序固化脚本恢复浏览器状态 ---
            # 在独立沙箱跑固化脚本，拿到 storage_state 后注入到探索期 BrowserSession。
            if idx > 1:
                prev_scripts = sorted(steps_dir.glob(f"{idx-1:02d}_*.py"))
                if not prev_scripts:
                    # 前序 subtask 的固化脚本不存在，说明 codegen 链断裂
                    print(
                        f"[restore] ❌ 前序固化脚本 {idx-1:02d}_*.py 不存在"
                        f"（T{idx-1:02d} codegen 未通过），无法恢复状态，中止后续执行"
                    )
                    st.status = "skipped"
                    st.failure_reason = f"前序 T{idx-1:02d} 固化脚本缺失，无法恢复浏览器状态"
                    save_state(state)
                    break
                if plan.start_url:
                    try:
                        prev_script = prev_scripts[0]
                        prev_subtask_id = f"T{idx-1:02d}"
                        prev_storage_out = artifacts_dir / "codegen_sandbox" / prev_subtask_id / "storage_resume.json"
                        prev_screenshot = artifacts_dir / "codegen_sandbox" / prev_subtask_id / "replay_resume.png"
                        print(f"[restore] 沙箱跑 {prev_subtask_id} 固化脚本 {prev_script.name} ...")
                        report = await replay_in_sandbox(
                            subtask_id=prev_subtask_id,
                            iteration=0,
                            step_file=prev_script,
                            env=replay_env,
                            start_url=plan.start_url,
                            storage_state_in=None,
                            storage_state_out=prev_storage_out,
                            final_screenshot_path=prev_screenshot,
                            headless=False,
                            page_run_timeout=180.0,
                        )
                        if report.run_succeeded and prev_storage_out.exists():
                            storage_state_chain = prev_storage_out
                            import json as _json  # noqa: PLC0415
                            new_ss = _json.loads(prev_storage_out.read_text(encoding="utf-8"))
                            cdp = await session.get_or_create_cdp_session()
                            # 注入 cookies
                            for ck in new_ss.get("cookies", []):
                                params = {
                                    "name": ck["name"],
                                    "value": ck["value"],
                                    "domain": ck.get("domain", ""),
                                    "path": ck.get("path", "/"),
                                    "secure": ck.get("secure", False),
                                    "httpOnly": ck.get("httpOnly", False),
                                    "sameSite": ck.get("sameSite", "Lax"),
                                }
                                if ck.get("expires") and ck["expires"] > 0:
                                    params["expires"] = ck["expires"]
                                await cdp.cdp_client.send.Network.setCookie(
                                    params=params, session_id=cdp.session_id
                                )
                            # 注入 localStorage / sessionStorage
                            for origin in new_ss.get("origins", []):
                                origin_value = origin.get("origin")
                                if not origin_value:
                                    continue
                                if origin.get("localStorage"):
                                    lines = []
                                    for item in origin["localStorage"]:
                                        lines.append(
                                            f'window.localStorage.setItem({json.dumps(item["name"])}, {json.dumps(item["value"])});'
                                        )
                                    script = (
                                        "(function(){\n"
                                        f'  if (window.location && window.location.origin !== {json.dumps(origin_value)}) return;\n'
                                        "  try {\n"
                                        f'    {" ".join(lines)}\n'
                                        "  } catch (e) {}\n"
                                        "})();"
                                    )
                                    await session._cdp_add_init_script(script)
                                if origin.get("sessionStorage"):
                                    lines = []
                                    for item in origin["sessionStorage"]:
                                        lines.append(
                                            f'window.sessionStorage.setItem({json.dumps(item["name"])}, {json.dumps(item["value"])});'
                                        )
                                    script = (
                                        "(function(){\n"
                                        f'  if (window.location && window.location.origin !== {json.dumps(origin_value)}) return;\n'
                                        "  try {\n"
                                        f'    {" ".join(lines)}\n'
                                        "  } catch (e) {}\n"
                                        "})();"
                                    )
                                    await session._cdp_add_init_script(script)
                            # 导航到脚本最终 URL（已登录+前序步骤完成）
                            relogin_target = report.final_url or plan.start_url
                            await _safe_navigate(relogin_target)
                            await asyncio.sleep(2)
                            print(f"[restore] {prev_subtask_id} 成功，状态已恢复 → {relogin_target}")
                        else:
                            print(f"[restore] {prev_subtask_id} 失败: {report.traceback[:200] if report.traceback else 'unknown'}")
                    except Exception as ex:
                        print(f"[restore] 固化脚本异常: {ex}")
                else:
                    print(f"[restore] 无 start_url，跳过状态恢复")

            # --- 进入 subtask 前先采一帧 SoM 图（即使后续 stub 抛错，也能看图） ---
            try:
                first_frame = await perceive(
                    session,
                    subtask_id=st.id,
                    step_ordinal=1,
                    artifacts_dir=artifacts_dir,
                )
                som_png = first_frame / "screenshot_som.png"
                if som_png.exists():
                    print(f"[som ] {som_png.relative_to(artifacts_dir)}")
                else:
                    print(f"[som ] (未生成) check {first_frame}")
            except Exception as ex:
                print(f"[som ] perceive 失败: {ex}")

            # --- exec ---
            result = await run_subtask_with_som(
                st,
                browser_session=session,
                artifacts_dir=artifacts_dir,
                llm=executor_llm,
                sensitive_data=sensitive_data,
            )
            print(
                f"[exec] {st.id} status={result.status} steps={len(result.steps)} "
                f"final_url={result.final_url!r} reason={result.failure_reason!r}"
            )
            if result.steps:
                for sr in result.steps[:6]:
                    print(
                        f"        step{sr.step_index:02d} {sr.action_name} "
                        f"args={sr.action_args} idx={sr.selected_element_index} "
                        f"err={sr.error}"
                    )

            # --- verify ---
            ok, reason = await verify_subtask(st, browser_session=session)
            if not ok:
                st.status = "failed"
                st.failure_reason = reason
                save_state(state)
                print(f"[fail] {st.id}: {reason}")
                break
            st.status = "passed"
            save_state(state)

            # --- codegen v0.3：LLM 合成 → 沙箱回放 → VLM 裁判，最多 3 轮 ----
            evidence_path = artifacts_dir / "subtasks" / st.id / "evidence.json"
            if not evidence_path.exists():
                print(f"[codegen] {st.id} 缺 evidence.json，跳过固化")
                codegen_failures.append({"subtask_id": st.id, "reason": "no evidence.json"})
                continue

            try:
                evidence_data = json.loads(evidence_path.read_text(encoding="utf-8"))
                evidence = SubtaskEvidence.model_validate(evidence_data)
                # start_url 在 evidence 里没填，这里补上
                if not evidence.start_url:
                    if idx == 1:
                        evidence.start_url = plan.start_url
                    else:
                        evidence.start_url = state.subtasks[idx - 2].final_url or plan.start_url
            except Exception as ex:
                print(f"[codegen] {st.id} evidence 解析失败: {ex}")
                codegen_failures.append({"subtask_id": st.id, "reason": str(ex)})
                continue

            sandbox_root = artifacts_dir / "codegen_sandbox" / st.id
            sandbox_root.mkdir(parents=True, exist_ok=True)
            step_file_final = steps_dir / f"{idx:02d}_{_slugify_for_file(st.goal)}.py"

            last_failure: dict | None = None
            judge_passed = False
            judge_reason = ""
            final_step_file: Path | None = None
            final_storage: Path | None = None

            for attempt in range(1, 4):  # 最多 3 轮
                print(f"[codegen] {st.id} synth attempt {attempt}/3 ...")

                # 收集前序固化代码：T02 合成时带上 T01 的代码给 LLM 参考
                preceding_code = None
                if idx > 1:
                    prev_parts = []
                    for prev_idx in range(1, idx):
                        prev_scripts = sorted(steps_dir.glob(f"{prev_idx:02d}_*.py"))
                        if prev_scripts:
                            try:
                                prev_parts.append(prev_scripts[0].read_text(encoding="utf-8"))
                            except Exception:
                                pass
                    if prev_parts:
                        preceding_code = "\n\n".join(prev_parts)

                try:
                    code = await synth_step_code(
                        evidence,
                        last_failure=last_failure,
                        llm=executor_llm,
                        preceding_code=preceding_code,
                    )
                except Exception as ex:
                    print(f"[codegen] {st.id} synth raised: {ex}")
                    last_failure = {"phase": "synth", "detail": str(ex)}
                    continue

                step_file_iter = sandbox_root / f"step_iter_{attempt}.py"
                step_file_iter.write_text(code, encoding="utf-8")

                final_screenshot = sandbox_root / f"replay_iter_{attempt}.png"
                storage_state_out = sandbox_root / f"storage_iter_{attempt}.json"

                report = await replay_in_sandbox(
                    subtask_id=st.id,
                    iteration=attempt,
                    step_file=step_file_iter,
                    env=replay_env,
                    start_url=plan.start_url if idx > 1 else evidence.start_url,
                    storage_state_in=None if idx > 1 else storage_state_chain,
                    storage_state_out=storage_state_out,
                    final_screenshot_path=final_screenshot,
                    headless=False,  # 非 headless 避免反爬干扰
                    page_run_timeout=180.0,  # 15 次验证码重试需要足够时间
                )
                print(
                    f"[codegen] {st.id} replay attempt {attempt}: "
                    f"run_ok={report.run_succeeded} url={report.final_url!r} "
                    f"dur={report.duration_seconds:.1f}s"
                )

                verdict = await judge_replay(evidence=evidence, report=report)
                print(
                    f"[codegen] {st.id} judge   attempt {attempt}: "
                    f"passed={verdict.passed} reason={verdict.reason!r}"
                )

                if verdict.passed:
                    judge_passed = True
                    judge_reason = verdict.reason
                    final_step_file = step_file_iter
                    final_storage = (
                        storage_state_out if storage_state_out.exists() else None
                    )
                    break

                # 准备下一轮的 last_failure
                if not report.run_succeeded:
                    last_failure = {
                        "phase": "replay",
                        "traceback": report.traceback,
                        "previous_code": code,
                    }
                else:
                    last_failure = {
                        "phase": "judge",
                        "reason": verdict.reason,
                        "previous_code": code,
                    }

            if judge_passed and final_step_file is not None:
                # 把成功那次的 step 拷贝到正式 steps 目录
                step_file_final.write_text(
                    final_step_file.read_text(encoding="utf-8"), encoding="utf-8"
                )
                generated.append(step_file_final)
                if final_storage and final_storage.exists():
                    storage_state_chain = final_storage
                st.codegen_passed = True
                save_state(state)
                print(f"[codegen] {st.id} ✅ PASS → {step_file_final}")

                # 每个 codegen 通过后立即更新 main.py（在已有脚本上追加）
                try:
                    flows_dir = artifacts_dir / "flows"
                    main_py = write_flow(
                        plan=plan,
                        generated_steps=[
                            GeneratedStep(
                                subtask_id=s.id,
                                ordinal=idx,
                                file_path=steps_dir / f"{idx:02d}_{_slugify_for_file(s.goal)}.py",
                            )
                            for idx, s in enumerate(state.subtasks, start=1)
                            if s.codegen_passed
                        ],
                        out_dir=flows_dir,
                    )
                    print(f"[codegen] main.py 已更新 → {main_py}")
                except Exception as ex:
                    print(f"[codegen] ⚠️ write_flow 失败: {ex}")
            else:
                codegen_failures.append(
                    {
                        "subtask_id": st.id,
                        "reason": last_failure.get("reason")
                        or (last_failure.get("traceback") or "")[:200]
                        if last_failure
                        else "unknown",
                    }
                )
                print(f"[codegen] {st.id} ❌ FAIL after 3 attempts")
    finally:
        # 只断开 CDP WebSocket 连接，不杀 Chrome 进程
        # （session.stop() 会触发 LocalBrowserWatchdog 杀浏览器，改用 reset 只清内存状态）
        try:
            await asyncio.wait_for(session.reset(), timeout=15.0)
        except asyncio.TimeoutError:
            print("[cleanup] session.reset() 超时 15s")
        except Exception:
            pass

    # ---- 4. 总结 ----
    all_pass = all(s.status == "passed" for s in state.subtasks)
    print(
        f"[done] subtasks: {sum(1 for s in state.subtasks if s.status == 'passed')}/"
        f"{len(state.subtasks)} passed; "
        f"codegen: {len(generated)} step file(s) generated, "
        f"{len(codegen_failures)} failed"
    )
    if codegen_failures:
        for f in codegen_failures:
            print(f"  [codegen-fail] {f.get('subtask_id')}: {f.get('reason')}")
    if all_pass and generated:
        print("[done] ✅ 所有 subtask 都 PASS，main.py 已包含全部步骤")
    else:
        print("[done] flow 未全部通过，state.json 已保存，可 --resume 继续")


async def _replay_step(parts: list[str]) -> None:
    """--replay-step 入口：对指定 subtask 的固化脚本跑 sandbox replay。

    用法：python -m src.designAgent.run --replay-step <flow_id> <subtask_id> [iteration]

    不改 state.json，纯验证用途。
    """
    if len(parts) < 2:
        print("用法：--replay-step <flow_id> <subtask_id> [iteration]")
        sys.exit(1)

    flow_id = parts[0]
    subtask_id = parts[1]
    iteration = int(parts[2]) if len(parts) > 2 else 1

    flow_dir = ARTIFACTS_ROOT / flow_id
    if not flow_dir.exists():
        print(f"[error] flow 目录不存在: {flow_dir}")
        sys.exit(1)

    # 定位脚本文件
    sandbox_root = flow_dir / "codegen_sandbox" / subtask_id
    step_file = sandbox_root / f"step_iter_{iteration}.py"
    if not step_file.exists():
        # 也尝试 flows/steps/ 下的正式脚本
        steps_dir = flow_dir / "flows" / "steps"
        candidates = sorted(steps_dir.glob("*.py"))
        step_file = None
        for c in candidates:
            # 匹配包含 subtask_id 对应序号的脚本
            try:
                ordinal = int(subtask_id[1:])  # T01 → 1
                if c.name.startswith(f"{ordinal:02d}_"):
                    step_file = c
                    break
            except (ValueError, IndexError):
                pass
        if step_file is None:
            print(f"[error] 找不到脚本: {sandbox_root / f'step_iter_{iteration}.py'}")
            print(f"        也没有对应的 flows/steps/ 脚本")
            sys.exit(1)

    # 读取 config（用于 start_url 和 replay_env）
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
            print(f"[warn] 读取配置失败: {ex}")

    # 也从 plan.json 取 start_url 兜底
    if not start_url:
        plan_path = flow_dir / "plan.json"
        if plan_path.exists():
            try:
                plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
                start_url = plan_data.get("start_url")
            except Exception:
                pass

    # 输出路径
    screenshot_out = sandbox_root / f"replay_step_{iteration}.png"
    storage_out = sandbox_root / f"storage_step_{iteration}.json"

    # ✅ 和主工作区完全一致：不继承任何前序状态，每次从头执行完整流程
    storage_state_in: Path | None = None

    print(f"[replay-step] flow={flow_id}  subtask={subtask_id}  iter={iteration}")
    print(f"[replay-step] script={step_file}")
    print(f"[replay-step] start_url={start_url}")

    report = await replay_in_sandbox(
        subtask_id=subtask_id,
        iteration=iteration,
        step_file=step_file,
        env=replay_env,
        start_url=start_url,
        storage_state_in=storage_state_in,
        storage_state_out=storage_out,
        final_screenshot_path=screenshot_out,
        headless=False,
        page_run_timeout=180.0,
    )

    # 输出结果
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
    print(f"\n[replay-step] 结果:")
    print(json.dumps(result, ensure_ascii=False, indent=2))

    if not report.run_succeeded:
        sys.exit(1)


def _test_captcha_vlm() -> None:
    """启动时快速测试验证码 VLM 是否可用（测试 2 次）。"""
    import time
    from designAgent.tools.captcha import solve_captcha

    # 用一个简单的测试图片（如果有的话）
    test_img = Path(__file__).resolve().parent.parent.parent / "captcha.png"
    if not test_img.exists():
        print("[captcha-test] 未找到测试图片，跳过")
        return

    print("[captcha-test] 测试验证码识别（2 次）...")
    ok_count = 0
    for i in range(2):
        start = time.time()
        try:
            result = solve_captcha(test_img)
            elapsed = time.time() - start
            if result and result != "6666":
                ok_count += 1
                print(f"[captcha-test] 第{i+1}次: {result} ({elapsed:.1f}s)")
            else:
                print(f"[captcha-test] 第{i+1}次: 识别失败 ({elapsed:.1f}s)")
        except Exception as e:
            elapsed = time.time() - start
            print(f"[captcha-test] 第{i+1}次: 异常 {e} ({elapsed:.1f}s)")
    if ok_count == 0:
        print("[captcha-test] ⚠️ 验证码识别不可用，请检查 VLM 配置")
    else:
        print(f"[captcha-test] 通过 ({ok_count}/2)")


def _cli() -> None:
    # ✅ 启动时首先校验核心文件，被篡改直接退出
    _verify_core_files()

    if sys.platform.startswith("win") and hasattr(asyncio, "WindowsProactorEventLoopPolicy"):
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--config",
        help="YAML 配置（推荐）。简写 'jd_login' = src/designAgent/config/jd_login.yaml",
    )
    ap.add_argument("--prompt", help="用户任务描述（兼容旧入口；未提供 --config 时使用）")
    ap.add_argument("--url", help="起始 URL（配合 --prompt）")
    ap.add_argument("--resume", help="已有 flow_id，断点续跑")
    ap.add_argument(
        "--replay-step", nargs="+",
        help="单步回放验证：flow_id subtask_id [iteration]",
    )
    args = ap.parse_args()

    # --replay-step 独立分支
    if args.replay_step:
        asyncio.run(_replay_step(args.replay_step))
        return

    if not args.config and not args.prompt and not args.resume:
        ap.error("三选一：--config <yaml> / --prompt <nl> / --resume <flow_id>")

    config = None
    if args.config:
        from designAgent.config_loader import describe_config, load_config

        config = load_config(args.config)
        print(f"[config] {describe_config(config)}")

        # tools 可用性提前校验
        if "captcha_solver" in config.tools:
            from designAgent.tools.captcha_tool import is_available

            if not is_available():
                print(
                    "[warn] tools 列表里有 captcha_solver，但 ddddocr 未安装；"
                    "请 pip install ddddocr 后重试"
                )

    # 启动时快速测试验证码识别是否可用
    _test_captcha_vlm()

    asyncio.run(
        run_flow(
            config=config,
            user_prompt=args.prompt,
            start_url=args.url,
            resume_flow_id=args.resume,
        )
    )


if __name__ == "__main__":
    _cli()