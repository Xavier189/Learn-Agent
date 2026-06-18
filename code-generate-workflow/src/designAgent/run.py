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
from designAgent.schemas import FlowState, Plan, Subtask  # noqa: E402
from designAgent.executor.perceiver import perceive  # noqa: E402
from designAgent.executor.som_runner import run_subtask_with_som  # noqa: E402
from designAgent.executor.verifier import verify_subtask  # noqa: E402
from designAgent.codegen import (  # noqa: E402
    resolve_locator,
    translate_action,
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


def _get_claude_workspace() -> Path:
    """获取 Claude Code 工作区路径"""
    return Path(os.getenv(
        "CLAUDE_CODE_WORKSPACE",
        r"D:\Workspace\Projects\Test\claude_test_tool",
    ))


def _sync_artifacts_to_claude(artifacts_dir: Path, flow_id: str, subtask_id: str | None = None, is_resume: bool = False):
    """同步 artifacts 到 Claude 工作区。

    启动时清理旧 flow 目录，然后：
    - resume：复制主工作区全部 evidence
    - 新建：创建骨架，后续每次探索完复制对应子任务 evidence
    """
    import shutil
    claude_workspace = _get_claude_workspace()
    if not claude_workspace.exists():
        print(f"[sync] ❌ Claude 工作区不存在: {claude_workspace}")
        return

    # 清理旧 flow 目录
    claude_artifacts_root = claude_workspace / "artifacts"
    if claude_artifacts_root.exists():
        for old_dir in claude_artifacts_root.iterdir():
            if old_dir.is_dir() and old_dir.name != flow_id:
                print(f"[sync] 清理旧目录: {old_dir.name}")
                shutil.rmtree(str(old_dir))

    claude_artifacts = claude_artifacts_root / flow_id

    if is_resume:
        # resume：整体复制主工作区
        if claude_artifacts.exists():
            shutil.rmtree(str(claude_artifacts))
        print(f"[sync] resume: 复制全部 artifacts → Claude 工作区")
        shutil.copytree(str(artifacts_dir), str(claude_artifacts))
    else:
        # 新建：创建骨架
        if not claude_artifacts.exists():
            print(f"[sync] 创建骨架: {claude_artifacts}")
            claude_artifacts.mkdir(parents=True, exist_ok=True)
            for f in ["config.yaml", "plan.json", "state.json"]:
                src = artifacts_dir / f
                if src.exists():
                    shutil.copy2(str(src), str(claude_artifacts / f))

        # 同步子任务 evidence
        if subtask_id:
            src_subtask = artifacts_dir / "subtasks" / subtask_id
            dst_subtask = claude_artifacts / "subtasks" / subtask_id
            if src_subtask.exists():
                print(f"[sync] 同步 {subtask_id} evidence → Claude 工作区")
                shutil.copytree(str(src_subtask), str(dst_subtask), dirs_exist_ok=True)


async def _codegen_via_claude_code(
    *,
    st: Subtask,
    idx: int,
    artifacts_dir: Path,
    steps_dir: Path,
    plan,
    config,
    replay_env: dict[str, str],
) -> tuple[bool, Path | None]:
    """调 Claude Code CLI 生成并自测固化脚本，交付到 flows/steps/。

    Claude Code 的 codegen 子代理会：
      1. 读 evidence.json + synth_system.md + 探索经验文档
      2. 生成脚本 → codegen_sandbox/T01/step_iter_N.py
      3. 调 --replay-step 测试，失败则修复重试
      4. 通过后写入 flows/steps/<NN>_<slug>.py + 更新 state.json

    本函数只负责调 CLI + 检查交付物是否就位。
    """
    # Claude Code 工作区：有 codegen agent 定义和 CLAUDE.md
    claude_workspace = os.getenv(
        "CLAUDE_CODE_WORKSPACE",
        r"D:\Workspace\Projects\Test\claude_test_tool",
    )
    claude_workspace = Path(claude_workspace)
    print(f"[codegen:claude_code] [1] 工作区路径: {claude_workspace} exists={claude_workspace.exists()}")
    if not claude_workspace.exists():
        print(f"[codegen:claude_code] ❌ 工作区不存在: {claude_workspace}")
        return False, None

    flow_id = plan.flow_id

    # 同步 artifacts 到 Claude 工作区（由外层 _sync_artifacts_to_claude 负责）
    claude_artifacts = claude_workspace / "artifacts" / flow_id
    if not claude_artifacts.exists():
        print(f"[codegen:claude_code] ❌ Claude 工作区缺少 artifacts/{flow_id}/")
        return False, None
    print(f"[codegen:claude_code] [2] artifacts 目录: {claude_artifacts}")

    # 记录交付前的 state.json 修改时间，用于事后验证 Claude Code 确实更新了它
    claude_state_path = claude_artifacts / "state.json"
    pre_mtime = claude_state_path.stat().st_mtime if claude_state_path.exists() else 0.0
    print(f"[codegen:claude_code] [3] state.json: {claude_state_path} exists={claude_state_path.exists()} pre_mtime={pre_mtime}")

    # 构造 prompt（包含 flow_id 让 Claude Code 精确定位目录）
    # 自包含规则：T02+ 必须读前序 flows/steps/ 脚本，在其基础上继续编写，
    # 生成从 start_url 开始、包含所有前序操作的完整脚本。
    preceding_hint = ""
    if idx > 1:
        prev_scripts = []
        for prev_idx in range(1, idx):
            prev_matches = sorted((claude_artifacts / "flows" / "steps").glob(f"{prev_idx:02d}_*.py"))
            if prev_matches:
                prev_scripts.append(f"artifacts/{flow_id}/flows/steps/{prev_matches[0].name}")
        if prev_scripts:
            preceding_hint = (
                f" 前序脚本已生成：{', '.join(prev_scripts)}。"
                "请先读取这些脚本，在其基础上继续编写，生成包含所有前序操作的自包含脚本"
                "（从 start_url 开始，包含登录、导航等全部步骤）。"
            )
    prompt = (
        f"按 CLAUDE.md 规则，读取 artifacts/{flow_id}/subtasks/{st.id}/evidence.json，"
        f"生成 {st.id} Playwright 固化脚本并测试验证，通过后交付。"
        f"{preceding_hint}"
    )

    print(f"[codegen:claude_code] [4] prompt: {prompt[:200]}")

    # 构造环境变量：继承当前进程 + 追加 ANTHROPIC 配置
    # Claude Code CLI 不读 .env，只读环境变量。
    # 优先用显式 ANTHROPIC_*；若未设则从 DASHSCOPE_* 推导反代的 Anthropic 端点。
    env = os.environ.copy()
    anthropic_base_url = os.getenv("ANTHROPIC_BASE_URL")
    anthropic_api_key = os.getenv("ANTHROPIC_API_KEY")
    if not anthropic_base_url:
        dashscope_base_url = os.getenv("DASHSCOPE_BASE_URL", "")
        if "xiaomimimo.com" in dashscope_base_url and "/v1" in dashscope_base_url:
            # MiMo：OpenAI 端点 .../v1 → Anthropic 端点 .../anthropic
            anthropic_base_url = dashscope_base_url.replace("/v1", "/anthropic")
            print(f"[codegen:claude_code] 映射 DASHSCOPE_BASE_URL → ANTHROPIC_BASE_URL={anthropic_base_url}")
        elif "mydamoxing.cn" in dashscope_base_url:
            # mydamoxing.cn：OpenAI 端点带 /v1，Anthropic 端点直接去掉 /v1（官方文档约定）
            anthropic_base_url = dashscope_base_url.rstrip("/").removesuffix("/v1")
            print(f"[codegen:claude_code] 映射 DASHSCOPE_BASE_URL → ANTHROPIC_BASE_URL={anthropic_base_url}")
    if not anthropic_api_key:
        anthropic_api_key = os.getenv("DASHSCOPE_API_KEY")
    if anthropic_base_url:
        env["ANTHROPIC_BASE_URL"] = anthropic_base_url
    if anthropic_api_key:
        env["ANTHROPIC_API_KEY"] = anthropic_api_key

    # 调试：打印映射结果
    print(f"[codegen:claude_code] [5] ANTHROPIC_BASE_URL={'set' if env.get('ANTHROPIC_BASE_URL') else 'MISSING'} = {env.get('ANTHROPIC_BASE_URL', '')}")
    print(f"[codegen:claude_code] [6] ANTHROPIC_API_KEY={'set' if env.get('ANTHROPIC_API_KEY') else 'MISSING'} = {env.get('ANTHROPIC_API_KEY', '')[:10]}...")

    # 调 Claude Code CLI
    # 注意：不要把 DASHSCOPE_MODEL（browser-use 模型）传给 --model，
    #       Claude Code 只认 Claude 模型，不支持豆包/mimo 等。
    #       Claude Code 会用自己的默认模型，或通过 ANTHROPIC_MODEL 环境变量配置。
    cmd = [
        "claude", "-p", f"@codegen {prompt}",
        "--max-turns", "50",
        "--permission-mode", "bypassPermissions",
        "--output-format", "stream-json",
        "--verbose",
    ]
    print(f"[codegen:claude_code] [7] 启动 Claude Code CLI，subtask={st.id} flow_id={flow_id}")
    print(f"[codegen:claude_code] [8] cmd={cmd}")
    print(f"[codegen:claude_code] [9] cwd={claude_workspace}")

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(claude_workspace),
            env=env,
        )
        print(f"[codegen:claude_code] [10] 子进程已启动, PID={proc.pid}，实时流式读取输出...")

        # 流式读取 stdout，逐行打印进度
        stdout_lines: list[str] = []
        stderr_chunks: list[bytes] = []
        timeout_sec = 1800

        async def _read_stderr():
            """后台读 stderr，避免缓冲区满导致死锁"""
            while True:
                chunk = await proc.stderr.read(4096)
                if not chunk:
                    break
                stderr_chunks.append(chunk)

        async def _read_stdout():
            """逐行读 stream-json，提取关键信息打印（分块读取避免 readline 缓冲区溢出）"""
            buf = b""
            while True:
                chunk = await proc.stdout.read(65536)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line_bytes, buf = buf.split(b"\n", 1)
                    line_text = line_bytes.decode(encoding="utf-8", errors="replace").rstrip()
                    if not line_text:
                        continue
                    stdout_lines.append(line_text)
                # 解析 stream-json 中的关键字段，精简打印
                try:
                    obj = json.loads(line_text)
                    # stream-json 每行一个 JSON 对象，关键字段：
                    #   type="assistant" → 模型输出文本
                    #   type="tool_use"  → 调用工具
                    #   type="result"    → 最终结果
                    msg_type = obj.get("type", "")
                    if msg_type == "assistant":
                        content = obj.get("message", {})
                        if isinstance(content, dict):
                            blocks = content.get("content", [])
                            for b in blocks if isinstance(blocks, list) else []:
                                if isinstance(b, dict) and b.get("type") == "text":
                                    text = b.get("text", "")[:200]
                                    if text.strip():
                                        print(f"  [claude] text: {text}")
                                elif isinstance(b, dict) and b.get("type") == "tool_use":
                                    print(f"  [claude] tool: {b.get('name', '?')}({json.dumps(b.get('input', {}), ensure_ascii=False)[:120]})")
                        elif isinstance(content, str) and content.strip():
                            print(f"  [claude] {content[:200]}")
                    elif msg_type == "result":
                        result_text = obj.get("result", "")
                        if isinstance(result_text, str) and result_text.strip():
                            print(f"  [claude] result: {result_text[:300]}")
                    elif msg_type == "system":
                        # 系统消息（如 token 用量等），精简打印
                        subtype = obj.get("subtype", "")
                        if subtype in ("init", "tool_result"):
                            print(f"  [claude] system: {subtype}")
                        elif subtype == "token_usage":
                            # 不打印每次 token 计数，避免刷屏
                            pass
                    # 其他类型忽略
                except (json.JSONDecodeError, AttributeError, TypeError):
                    # 非 JSON 行，直接打印（可能是错误或调试信息）
                    print(f"  [claude] raw: {line_text[:200]}")

        try:
            await asyncio.wait_for(
                asyncio.gather(_read_stdout(), _read_stderr(), proc.wait()),
                timeout=timeout_sec,
            )
        except asyncio.TimeoutError:
            print(f"[codegen:claude_code] ❌ Claude Code 超时（{timeout_sec}s），杀进程...")
            try:
                proc.kill()
            except Exception:
                pass
            return False, None

        stdout = b"\n".join(l.encode("utf-8") for l in stdout_lines)
        stderr = b"".join(stderr_chunks)
        print(f"[codegen:claude_code] [11] 子进程结束, returncode={proc.returncode}, stdout={len(stdout)}B, stderr={len(stderr)}B")

    except FileNotFoundError:
        print(f"[codegen:claude_code] ❌ claude CLI 未找到，请确认已安装并在 PATH 中")
        return False, None

    # 输出 Claude Code 的 stdout/stderr（调试用）
    if stdout:
        out_text = stdout.decode(encoding="utf-8", errors="replace")
        # 只打印最后 2000 字符，避免刷屏
        if len(out_text) > 2000:
            print(f"[codegen:claude_code] [12] stdout(尾部2000): ...{out_text[-2000:]}")
        else:
            print(f"[codegen:claude_code] [12] stdout: {out_text}")
    if stderr:
        err_text = stderr.decode(encoding="utf-8", errors="replace")
        print(f"[codegen:claude_code] [13] stderr(前500): {err_text[:500]}")
    if proc.returncode != 0:
        err_msg = stderr.decode(encoding="utf-8", errors="replace")[:500] if stderr else ""
        print(f"[codegen:claude_code] ❌ Claude Code 返回码={proc.returncode}: {err_msg}")

    # ---- 验证交付物 ----
    print(f"[codegen:claude_code] [14] 开始验证交付物...")
    # 1. 检查 flows/steps/<NN>_*.py 是否存在
    step_file_pattern = f"{idx:02d}_*.py"
    steps_path = claude_artifacts / "flows" / "steps"
    print(f"[codegen:claude_code] [15] 查找交付脚本: {steps_path}/{step_file_pattern} exists={steps_path.exists()}")
    delivered_scripts = sorted(steps_path.glob(step_file_pattern))

    if not delivered_scripts:
        print(f"[codegen:claude_code] ❌ 交付脚本不存在: artifacts/{flow_id}/flows/steps/{step_file_pattern}")
        return False, None
    print(f"[codegen:claude_code] [16] 找到交付脚本: {[s.name for s in delivered_scripts]}")

    # 2. 检查 state.json 是否被 Claude Code 更新过
    if claude_state_path.exists():
        post_mtime = claude_state_path.stat().st_mtime
        if post_mtime <= pre_mtime:
            print(f"[codegen:claude_code] ⚠️ state.json 未被更新（可能是旧残留），pre_mtime={pre_mtime}, post_mtime={post_mtime}")
        else:
            print(f"[codegen:claude_code] [17] state.json 已更新, pre_mtime={pre_mtime} → post_mtime={post_mtime}")

    # 3. 读取 state.json 确认 codegen_passed
    import re as _re

    def _diagnose_state_json(raw: str, path: Path) -> None:
        """打印 state.json 出错位置上下文，辅助定位 Claude Code Edit 导致的损坏。"""
        try:
            lines = raw.splitlines()
            m = _re.search(r'line (\d+) column (\d+)', str(raw))
            if not m:
                # 从最近一次 JSONDecodeError 提取
                pass
            print(f"[codegen:claude_code] ❌ state.json 路径: {path}")
            print(f"[codegen:claude_code] ❌ state.json 大小: {path.stat().st_size}B, 行数: {len(lines)}")
        except Exception:
            pass

    claude_state = None
    try:
        claude_raw = claude_state_path.read_text(encoding="utf-8")
        claude_state = json.loads(claude_raw)
    except json.JSONDecodeError as first_err:
        print(f"[codegen:claude_code] ⚠️ state.json 格式错误: {first_err}")
        _diagnose_state_json(claude_raw, claude_state_path)

        # 兜底 1: 去 trailing comma（,} 或 ,]）
        try:
            fixed = _re.sub(r',\s*([}\]])', r'\1', claude_raw)
            claude_state = json.loads(fixed)
            print(f"[codegen:claude_code] ✅ trailing comma 修复成功")
        except json.JSONDecodeError:
            pass

        # 兜底 2: 去注释行（// ...）+ 去 trailing comma
        if claude_state is None:
            try:
                no_comments = _re.sub(r'//.*?$', '', fixed, flags=_re.MULTILINE)
                claude_state = json.loads(no_comments)
                print(f"[codegen:claude_code] ✅ 注释+trailing comma 修复成功")
            except json.JSONDecodeError:
                pass

        # 兜底 3: 提取 codegen_passed 字段（正则兜底，结构不一定完整但字段值可读）
        if claude_state is None:
            print(f"[codegen:claude_code] ⚠️ 常规修复失败，尝试正则提取 codegen_passed...")
            try:
                # 从原始文本中提取每个 subtask 的 id 和 codegen_passed
                subtask_pattern = _re.compile(
                    r'"id"\s*:\s*"(T\d+)".*?"codegen_passed"\s*:\s*(true|false)',
                    _re.DOTALL,
                )
                matches = subtask_pattern.findall(claude_raw)
                if matches:
                    # 重建最小可用的 state dict
                    subtasks = []
                    for sid, cp in matches:
                        subtasks.append({"id": sid, "codegen_passed": cp == "true"})
                    claude_state = {"subtasks": subtasks}
                    print(f"[codegen:claude_code] ✅ 正则提取成功: {[(s['id'], s['codegen_passed']) for s in subtasks]}")
                else:
                    print(f"[codegen:claude_code] ❌ 正则提取失败，未找到 codegen_passed 字段")
                    _diagnose_state_json(claude_raw, claude_state_path)
                    return False, None
            except Exception as ex:
                print(f"[codegen:claude_code] ❌ 正则提取异常: {ex}")
                return False, None

    try:
        subtask_states = {s["id"]: s for s in claude_state.get("subtasks", [])}
        subtask_state = subtask_states.get(st.id, {})
        codegen_passed = subtask_state.get("codegen_passed", False)
        print(f"[codegen:claude_code] [18] state.json {st.id} codegen_passed={codegen_passed}")
        if not codegen_passed:
            print(f"[codegen:claude_code] ❌ state.json 中 {st.id} codegen_passed=false")
            return False, None
    except Exception as ex:
        print(f"[codegen:claude_code] ❌ 读取 state.json 失败: {ex}")
        print(f"[codegen:claude_code] ❌ state.json 路径: {claude_state_path}")
        print(f"[codegen:claude_code] ❌ state.json 大小: {claude_state_path.stat().st_size}B")
        # 打印出错位置附近的内容，方便定位
        try:
            raw = claude_state_path.read_text(encoding="utf-8")
            lines = raw.splitlines()
            # 从异常信息中提取行号（如果有）
            err_str = str(ex)
            import re as _re
            m = _re.search(r'line (\d+)', err_str)
            if m:
                err_line = int(m.group(1))
                start = max(0, err_line - 3)
                end = min(len(lines), err_line + 3)
                print(f"[codegen:claude_code] ❌ state.json 出错位置 (line {err_line}) 上下文:")
                for i in range(start, end):
                    marker = " >>>" if i + 1 == err_line else "    "
                    print(f"  {marker} {i + 1:3d}: {lines[i]}")
            else:
                # 没有行号信息，打印前 30 行
                print(f"[codegen:claude_code] ❌ state.json 内容 (前30行):")
                for i, line in enumerate(lines[:30]):
                    print(f"  {i + 1:3d}: {line}")
        except Exception:
            pass
        return False, None

    # 4. 检查脚本内容是否满足契约（有 async def run 函数）
    delivered_script = delivered_scripts[0]
    script_content = delivered_script.read_text(encoding="utf-8")
    has_run_fn = "async def run" in script_content
    print(f"[codegen:claude_code] [19] 脚本 {delivered_script.name} size={len(script_content)}B has_async_def_run={has_run_fn}")
    if not has_run_fn:
        print(f"[codegen:claude_code] ❌ 交付脚本缺少 async def run 函数: {delivered_script}")
        return False, None

    # ---- 拷贝交付物回主仓库 ----
    step_file_final = steps_dir / f"{idx:02d}_{_slugify_for_file(st.goal)}.py"

    # 拷贝正式脚本
    step_file_final.write_text(script_content, encoding="utf-8")
    print(f"[codegen:claude_code] 拷贝脚本: {delivered_script.name} → {step_file_final}")

    # 拷贝 codegen_sandbox 迭代文件（保留调试历史）
    import shutil
    sandbox_src = claude_artifacts / "codegen_sandbox" / st.id
    sandbox_dst = artifacts_dir / "codegen_sandbox" / st.id
    if sandbox_src.exists():
        for f in sandbox_src.iterdir():
            if f.is_file():
                sandbox_dst.mkdir(parents=True, exist_ok=True)
                dst_file = sandbox_dst / f.name
                shutil.copy2(str(f), str(dst_file))

    print(f"[codegen:claude_code] ✅ {st.id} 交付完成 → {step_file_final}")

    # 从拷贝回来的 sandbox 中找 storage_state（回放产出的 cookies）
    storage_path: Path | None = None
    if sandbox_dst.exists():
        for sf in sorted(sandbox_dst.glob("storage_step_*.json")):
            storage_path = sf
    print(f"[codegen:claude_code] storage_state={'found' if storage_path else 'none'} {storage_path}")
    return True, storage_path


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
        flow_id = plan.flow_id
        print(f"[resume] flow_id={flow_id}  artifacts={artifacts_dir}")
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

    # ---- 同步骨架到 Claude 工作区 ----
    _sync_artifacts_to_claude(artifacts_dir, flow_id, is_resume=bool(resume_flow_id))

    # ---- 2. 启动 BrowserSession ----
    headless = config.constraints.headless if config else False
    print(
        f"[asyncio] policy={asyncio.get_event_loop_policy().__class__.__name__} "
        f"loop={type(asyncio.get_running_loop()).__name__}"
    )
    # 从 system.yaml 读取浏览器配置，有默认值兜底
    try:
        from designAgent.config_loader import load_system_config
        _sys_cfg = load_system_config().get("browser_use", {})
    except Exception:
        _sys_cfg = {}
    window_size = {
        "width": _sys_cfg.get("window_width", 1366),
        "height": _sys_cfg.get("window_height", 900),
    }
    viewport = {
        "width": _sys_cfg.get("viewport_width", 1280),
        "height": _sys_cfg.get("viewport_height", 800),
    }
    # no_viewport=True：让 Chrome 按 window_size 自适应渲染区域，
    # 规避新建 tab + AgentFocusChanged 时连续两次 _cdp_set_viewport 触发的 WS 抖动。
    session = BrowserSession(
        headless=headless,
        window_size=window_size,
        viewport=viewport,
        no_viewport=True,
        # keep_alive=True：browser-use Agent.run() 完成（done）后默认会 kill BrowserSession，
        # 我们一个 flow 里要跑多个 subtask + 自家 verifier 还要再访问浏览器，
        # 必须让浏览器活到 run.py 自己显式 stop。
        keep_alive=True,
        # 媒体权限预授权：外呼/呼叫中心等需要麦克风的网页，缺此配置会弹权限框卡死。
        # 对不需要麦克风的网页零副作用。
        permissions=['clipboardReadWrite', 'notifications'],
        # Chrome 启动参数：跳过媒体设备选择弹框 + 允许音频自动播放。
        # 高 DPI 适配：Windows 显示缩放（>100%）+ no_viewport 组合在初始化期偶发
        # "viewport 报 1280x800 但 layer 只有几百像素，内容缩到左上角"。原因是
        # OS DPI 缩放因子和 CDP setDeviceMetricsOverride 的下发时机存在竞态。
        # --force-device-scale-factor=1 让 Chromium 子进程对 Windows 缩放完全免疫，
        # 用 1.0 的内部 dpr 渲染；--high-dpi-support=1 保证字体抗锯齿仍走高 DPI 路径。
        args=[
            '--use-fake-ui-for-media-stream',
            '--autoplay-policy=no-user-gesture-required',
            '--force-device-scale-factor=1',
            '--high-dpi-support=1',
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

            # --- 确保 BrowserSession 可用 ---
            # codegen 阶段不再主动 stop session（stop 会杀浏览器进程），
            # 但如果 CDP 空闲超时断连，这里仍需重启。
            if not session.is_cdp_connected:
                print(f"[session] BrowserSession 已断开，重新启动...")
                try:
                    await asyncio.wait_for(session.start(), timeout=30.0)
                except Exception as ex:
                    print(f"[session] ❌ 重启 BrowserSession 失败: {ex}")
                    st.status = "failed"
                    st.failure_reason = f"BrowserSession 重启失败: {ex}"
                    save_state(state)
                    break

                # 验证 CDP 客户端真正可用（start 可能静默失败）
                try:
                    cdp_check = await asyncio.wait_for(
                        session.get_or_create_cdp_session(), timeout=10.0
                    )
                    if cdp_check is None:
                        raise RuntimeError("get_or_create_cdp_session returned None")
                    print(f"[session] CDP 健康检查通过")
                except Exception as cdp_ex:
                    print(f"[session] CDP 健康检查失败: {cdp_ex}，尝试完整重启...")
                    try:
                        await asyncio.wait_for(session.stop(), timeout=10.0)
                    except Exception:
                        pass
                    try:
                        await asyncio.wait_for(session.start(), timeout=30.0)
                        cdp_check = await asyncio.wait_for(
                            session.get_or_create_cdp_session(), timeout=10.0
                        )
                        if cdp_check is None:
                            raise RuntimeError("retry get_or_create_cdp_session returned None")
                        print(f"[session] 完整重启后 CDP 可用")
                    except Exception as ex2:
                        print(f"[session] ❌ 完整重启后 CDP 仍不可用: {ex2}")
                        st.status = "failed"
                        st.failure_reason = f"BrowserSession CDP 重启失败: {ex2}"
                        save_state(state)
                        break

            # --- idx > 1：回放前序固化脚本恢复浏览器状态 ---
            # 两种场景都需要注入：
            #   正常运行：CDP 可能在 codegen 期间断开重连，session 重启后丢失登录态；
            #            即使 CDP 没断，codegen replay 产出的 storage_state 也比探索期更可靠。
            #   断点续跑（--resume）：浏览器被重启过，完全没有之前的登录态。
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
                        # 沙箱回放最多重试 2 次（验证码等瞬时问题可能第一次失败）
                        report = None
                        for restore_attempt in range(1, 3):
                            print(f"[restore] 沙箱跑 {prev_subtask_id} 固化脚本 {prev_script.name} attempt {restore_attempt}/2 ...")
                            report = await replay_in_sandbox(
                                subtask_id=prev_subtask_id,
                                iteration=restore_attempt,
                                step_file=prev_script,
                                env=replay_env,
                                start_url=plan.start_url,
                                storage_state_in=None,
                                storage_state_out=prev_storage_out,
                                final_screenshot_path=prev_screenshot,
                                headless=False,
                                page_run_timeout=360.0,
                            )
                            if report.run_succeeded:
                                break
                            print(f"[restore] attempt {restore_attempt} 失败: {report.traceback[:200] if report.traceback else 'unknown'}")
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

            # --- exec 失败立即短路：不 verify、不 codegen、不继续后续 subtask ---
            if result.status == "failed":
                st.status = "failed"
                st.failure_reason = result.failure_reason or "executor reported failed"
                st.final_url = result.final_url or st.final_url
                save_state(state)
                print(
                    f"[fail] {st.id}: executor 自报失败，终止后续 subtask "
                    f"(reason={st.failure_reason!r})"
                )
                break

            # --- verify ---
            # claude_code 模式跳过主流程 verify（Claude Code 自己会验证）
            codegen_mode = config.constraints.codegen_mode if config else "llm"
            if codegen_mode == "claude_code":
                print(f"[verify] {st.id} claude_code 模式跳过主流程 verify")
                ok, reason = True, "skipped (claude_code)"
            else:
                print(f"[verify] {st.id} 开始验证...")
                ok, reason = await verify_subtask(st, browser_session=session)
                print(f"[verify] {st.id} 结果: ok={ok} reason={reason}")
            if not ok:
                st.status = "failed"
                st.failure_reason = reason
                save_state(state)
                print(f"[fail] {st.id}: {reason}")
                break
            st.status = "passed"
            save_state(state)

            # --- 同步子任务 evidence 到 Claude 工作区 ---
            _sync_artifacts_to_claude(artifacts_dir, flow_id, subtask_id=st.id)

            # --- codegen ----
            evidence_path = artifacts_dir / "subtasks" / st.id / "evidence.json"
            print(f"[codegen] {st.id} evidence_path={evidence_path} exists={evidence_path.exists()}")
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

            # 根据配置选择 codegen 路径
            codegen_mode = config.constraints.codegen_mode if config else "llm"
            codegen_ok = False
            final_step_file: Path | None = None
            final_storage: Path | None = None

            if codegen_mode == "claude_code":
                # --- Claude Code 路径：调 CLI 生成并自测，交付到 flows/steps/ ---
                # 不调 session.stop() —— stop() 会杀浏览器进程，
                # 之后 start() 重启可能因 CDP 时序问题无法正确初始化。
                # Claude Code 自己会开独立浏览器做沙箱回放，不需要主进程的 session。
                # 保持 session 活着，下一个 subtask 开始时检查 CDP 是否仍可用。

                codegen_ok, claude_storage = await _codegen_via_claude_code(
                    st=st,
                    idx=idx,
                    artifacts_dir=artifacts_dir,
                    steps_dir=steps_dir,
                    plan=plan,
                    config=config,
                    replay_env=replay_env,
                )
                if codegen_ok:
                    final_step_file = step_file_final
                    if claude_storage and claude_storage.exists():
                        final_storage = claude_storage
            else:
                # --- LLM 路径：合成 → 沙箱回放 → VLM 裁判，最多 3 轮 ---
                last_failure: dict | None = None
                judge_passed = False
                judge_reason = ""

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
                        page_run_timeout=360.0,  # 15 次验证码重试需要足够时间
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

                codegen_ok = judge_passed

            # --- 交付收尾（两种路径共用）---
            if codegen_ok and final_step_file is not None:
                # 把成功那次的 step 拷贝到正式 steps 目录
                # （Claude Code 路径已在 _codegen_via_claude_code 中拷贝，这里仅 LLM 路径需要）
                if codegen_mode == "llm":
                    step_file_final.write_text(
                        final_step_file.read_text(encoding="utf-8"), encoding="utf-8"
                    )
                generated.append(step_file_final)
                if final_storage and final_storage.exists():
                    storage_state_chain = final_storage
                st.codegen_passed = True
                save_state(state)
                print(f"[codegen] {st.id} ✅ PASS → {step_file_final}")

            else:
                codegen_failures.append(
                    {
                        "subtask_id": st.id,
                        "reason": "Claude Code 交付失败"
                        if codegen_mode == "claude_code"
                        else (
                            last_failure.get("reason")
                            or (last_failure.get("traceback") or "")[:200]
                            if last_failure
                            else "unknown"
                        ),
                    }
                )
                print(f"[codegen] {st.id} ❌ FAIL ({codegen_mode} mode)")
    finally:
        # 只断开 CDP WebSocket 连接，不杀 Chrome 进程
        # （session.stop() 会触发 LocalBrowserWatchdog 杀浏览器，改用 reset 只清内存状态）
        # 如果 claude_code 模式已 stop 了 session，跳过 reset
        if session.is_cdp_connected:
            try:
                await asyncio.wait_for(session.reset(), timeout=15.0)
            except asyncio.TimeoutError:
                print("[cleanup] session.reset() 超时 15s")
            except Exception:
                pass
        else:
            print("[cleanup] session 已断开，跳过 reset")

    # ---- 3.5 强制清理残留子进程（Chrome 等），防止 asyncio 退出卡死 ----
    import subprocess as _subprocess  # noqa: PLC0415
    try:
        _subprocess.run(
            ["taskkill", "/F", "/IM", "chrome.exe"],
            stdout=_subprocess.DEVNULL,
            stderr=_subprocess.DEVNULL,
            timeout=5,
        )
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
        print("[done] ✅ 所有 subtask 都 PASS，固化脚本已全部生成")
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
        page_run_timeout=360.0,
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


def _cli() -> None:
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