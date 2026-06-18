"""
designAgent.executor.som_runner · 把 SoM 截图注入 browser-use Agent
=====================================================================

v0.3 新增：subtask 跑完后落盘 evidence.json，供后续 LLM 合成 Playwright 脚本。
保留：原 ExecutionResult.steps（精简版）以兼容当前 codegen；新增的丰富证据
统一走 SubtaskEvidence。
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any, Literal

from ..schemas import (
    ActionEvidence,
    ExecutionResult,
    StepEvidence,
    StepRecord,
    Subtask,
    SubtaskEvidence,
)
from .perceiver import perceive


def _load_default_system_prompt() -> str:
    p = Path(__file__).resolve().parent / "prompts" / "som_system.md"
    if not p.exists():
        return ""
    return p.read_text(encoding="utf-8").strip()


def _render_verify_block(subtask: Subtask) -> str:
    """把子任务的"完成信号"渲染成给 Agent 看的提示。

    v0.2 软验收：success_signal 是自然语言描述，直接展示即可。
    """
    signal = (subtask.verify.success_signal or "").strip()
    if signal:
        return f"完成信号（达到此状态即可结束当前 subtask）：\n{signal}"
    return "完成信号：未明确指定，请围绕子任务 goal 推进，达成即视为完成。"


def _collect_sensitive_keys(sensitive_data: dict) -> list[str]:
    """browser-use sensitive_data 支持两种格式：
       1) {"username": "...", "password": "..."}                 → 全局
       2) {"https://x.com": {"username": "...", "password": ...}} → 按域名
    返回所有可用占位符 key（去重保序）。"""
    keys: list[str] = []
    seen: set[str] = set()
    for k, v in sensitive_data.items():
        if isinstance(v, dict):
            for sub_k in v.keys():
                if sub_k not in seen:
                    seen.add(sub_k)
                    keys.append(sub_k)
        else:
            if k not in seen:
                seen.add(k)
                keys.append(k)
    return keys


def _pick_selected_index(action_name: str, action_args: dict[str, Any]) -> int | None:
    if "index" in action_args and isinstance(action_args["index"], int):
        return action_args["index"]
    if "element_index" in action_args and isinstance(action_args["element_index"], int):
        return action_args["element_index"]
    if action_name in {"click", "input", "scroll"}:
        val = action_args.get("index")
        return val if isinstance(val, int) else None
    return None


def _extract_actions(history_item) -> list[tuple[str, dict[str, Any]]]:
    """提取一个 step 内所有 action（browser-use 一个 step 可能输出多个 ▶️）。

    返回 [(action_name, action_args), ...]；若没有 action 则返回 []。
    """
    mo = getattr(history_item, "model_output", None)
    if mo is None or not getattr(mo, "action", None):
        return []

    out: list[tuple[str, dict[str, Any]]] = []
    for action_obj in mo.action:
        try:
            action_dump = action_obj.model_dump(exclude_none=True)
        except Exception:
            continue
        if not action_dump:
            continue
        action_name = next(iter(action_dump.keys()))
        raw_args = action_dump.get(action_name) or {}
        action_args = raw_args if isinstance(raw_args, dict) else {}
        out.append((action_name, action_args))
    return out


def _serialize_interacted_element(elem) -> dict | None:
    """把 browser-use 的 DOMInteractedElement / DOMRect 转 JSON 友好 dict。

    目标元素已被 browser-use 在 history.history[i].state.interacted_element 里记好，
    每个 action 一项（无 action 则为 None）。我们调它的 to_dict() 即可。
    """
    if elem is None:
        return None
    try:
        return elem.to_dict()  # DOMInteractedElement 自带 to_dict
    except Exception:
        # 兜底：尽量取关键字段
        try:
            return {
                "node_name": getattr(elem, "node_name", None),
                "x_path": getattr(elem, "x_path", None) or getattr(elem, "xpath", None),
                "ax_name": getattr(elem, "ax_name", None),
                "attributes": getattr(elem, "attributes", None),
            }
        except Exception:
            return None


def _arg_has_secret(args: dict[str, Any]) -> bool:
    """检测 args 里是否含 <secret>xxx</secret> 占位符（只看 text/value 类字段）。"""
    for k, v in args.items():
        if isinstance(v, str) and "<secret>" in v and "</secret>" in v:
            return True
    return False


def _find_start_step_ordinal(artifacts_dir: Path, subtask_id: str) -> int:
    steps_root = artifacts_dir / "subtasks" / subtask_id / "steps"
    if not steps_root.exists():
        return 1
    max_ord = 0
    for d in steps_root.iterdir():
        if d.is_dir() and d.name.isdigit():
            max_ord = max(max_ord, int(d.name))
    return max_ord + 1


@contextlib.asynccontextmanager
async def _som_screenshot_patch(*, browser_session, subtask_id: str, artifacts_dir: Path):
    # browser-use BrowserSession 是 pydantic v2 BaseModel，不允许常规属性赋值
    # （会抛 ValidationError: Object has no attribute 'take_screenshot'）。
    # 用 object.__setattr__ 绕过校验，对于实例方法替换没有副作用。
    original_take_screenshot = browser_session.take_screenshot
    captured_dirs: list[Path] = []
    step_ordinal = _find_start_step_ordinal(artifacts_dir, subtask_id)

    async def patched_take_screenshot(*args, **kwargs):
        nonlocal step_ordinal
        out_dir = await perceive(
            browser_session,
            subtask_id=subtask_id,
            step_ordinal=step_ordinal,
            artifacts_dir=artifacts_dir,
        )
        captured_dirs.append(out_dir)
        step_ordinal += 1

        som_png = out_dir / "screenshot_som.png"
        if som_png.exists():
            data = som_png.read_bytes()
            path = kwargs.get("path")
            if path:
                Path(path).write_bytes(data)
            return data

        return await original_take_screenshot(*args, **kwargs)

    object.__setattr__(browser_session, "take_screenshot", patched_take_screenshot)
    try:
        yield captured_dirs
    finally:
        object.__setattr__(browser_session, "take_screenshot", original_take_screenshot)


async def run_subtask_with_som(
    subtask: Subtask,
    *,
    browser_session,
    artifacts_dir: Path,
    llm=None,
    system_prompt_extra: str | None = None,
    sensitive_data: dict | None = None,
) -> ExecutionResult:
    from browser_use import Agent  # noqa: PLC0415

    prompt_extra = (system_prompt_extra or _load_default_system_prompt()).strip()
    task_text = (
        f"{subtask.goal}\n\n"
        f"{_render_verify_block(subtask)}\n\n"
        "## 行动前自检（每步必读，与 system prompt 中的规则等价提醒）\n"
        "1. 选 [index] 必须用最新的 SoM 截图为准，DOM 文本只作辅助；同名/歧义元素以截图位置和颜色判定\n"
        "2. **点击选项 ≠ 数据已切换**：点完下拉框/列表选项后，页面可能还显示上一次的旧数据。"
        "如果你看到'无客户'/'空列表'等状态，先问自己——'这是我刚才操作的结果，还是之前的残留？'"
        "不确定时必须先点确认按钮再看结果，不要直接判定当前选项无数据\n"
        "3. 单个动作失败时**不准立刻** `done(success=False)`，先做下面任意一项再决定：\n"
        "   - 重读最新 SoM 截图，[index] 可能已变\n"
        "   - 检查是否被弹窗/遮罩挡住，先关掉\n"
        "   - 滚动后重新读图\n"
        "   - 换一个语义等价的 [index]\n"
        "   判定此路不通前**至少尝试过 3 种不同 [index] 或路径**\n"
        "4. `done(success=True)` 必须有 verify 条件实际达成的证据（URL/页面文本能对上）\n"
        "5. `done(success=False)` 时 reason 写清：试过哪些 [index]、看到什么页面反馈、为什么判失败"
    )

    # 把 sensitive_data 的 key 列出来，提示 LLM「凭据可用、用占位符引用」
    if sensitive_data:
        placeholders = _collect_sensitive_keys(sensitive_data)
        if placeholders:
            task_text += (
                "\n\n可用凭据占位符（在动作里直接引用同名占位符，框架会替换为真实值；"
                "你不会看到也不需要看到明文）：\n- "
                + "\n- ".join(placeholders)
            )

    # 每步最多几个 action：默认 1（强制一步一个，确保每步都能观察到 DOM 变化）
    # 验证码等需要同一步多 action 的 subtask 可由 planner 显式设为更大值
    _max_aps = subtask.max_actions_per_step if subtask.max_actions_per_step is not None else 1

    agent_kwargs = dict(
        task=task_text,
        llm=llm,
        browser_session=browser_session,
        extend_system_message=prompt_extra or None,
        # max_failures 是「连续解析/执行失败」的容忍数，到了就强制 done(success=False)。
        # mimo 等 reasoning 模型偶发输出格式抖动需要缓冲，给个比较宽的下限（8），
        # 上层 retries 用于业务层重试，与 LLM 输出抖动不是同一回事。
        max_failures=max(8, subtask.retries + 1),
        max_actions_per_step=_max_aps,
    )
    if sensitive_data:
        agent_kwargs["sensitive_data"] = sensitive_data

    try:
        async with _som_screenshot_patch(
            browser_session=browser_session,
            subtask_id=subtask.id,
            artifacts_dir=artifacts_dir,
        ) as captured_dirs:
            agent = Agent(**agent_kwargs)
            history = await agent.run(max_steps=subtask.max_steps)

        steps: list[StepRecord] = []
        evidence_steps: list[StepEvidence] = []

        for i, h in enumerate(history.history, start=1):
            actions = _extract_actions(h)  # 多 action 全收
            out_dir = captured_dirs[i - 1] if i - 1 < len(captured_dirs) else None

            # captured_dirs 兜底：browser-use 0.12.x 内部不一定走我们 patch 的
            # take_screenshot（它直接走 dom_watchdog）。退而求其次用约定路径。
            if out_dir is None:
                out_dir = artifacts_dir / "subtasks" / subtask.id / "steps" / f"{i:03d}"
                if not out_dir.exists():
                    # 再退：第 1 步用 run.py 进 subtask 前预采的 001
                    fallback = artifacts_dir / "subtasks" / subtask.id / "steps" / "001"
                    if fallback.exists():
                        out_dir = fallback
                    else:
                        out_dir = None

            sel_map_path = (out_dir / "selector_map.json") if out_dir else None
            som_path = (out_dir / "screenshot_som.png") if out_dir else None
            raw_path = (out_dir / "screenshot.png") if out_dir else None
            llm_dom_path = (out_dir / "llm_dom.txt") if out_dir else None
            outer_html_path = (out_dir / "outer_html.html") if out_dir else None
            page_feedback_path = (out_dir / "page_feedback.txt") if out_dir else None

            # interacted_element：browser-use 已在 h.state.interacted_element 里
            # 按 mo.action 顺序对齐，每个 action 一项（可能为 None）
            interacted = list(getattr(h.state, "interacted_element", None) or [])

            # ActionResult 错误信息（按 action 索引）
            action_results = list(getattr(h, "result", []) or [])

            # LLM 思路（整个 step 共享）
            llm_thought = None
            llm_eval = None
            mo = getattr(h, "model_output", None)
            if mo is not None:
                llm_thought = getattr(mo, "thinking", None) or getattr(mo, "next_goal", None)
                llm_eval = getattr(mo, "evaluation_previous_goal", None)

            # ---- 老 StepRecord（兼容现有 codegen 流水）：每个 action 一行 ----
            for j, (a_name, a_args) in enumerate(actions):
                selected_index = _pick_selected_index(a_name, a_args)
                err = None
                if j < len(action_results):
                    err = getattr(action_results[j], "error", None)
                steps.append(
                    StepRecord(
                        step_index=len(steps) + 1,
                        action_name=a_name,
                        action_args=a_args,
                        selected_element_index=selected_index,
                        selector_map_snapshot_path=(
                            sel_map_path if sel_map_path and sel_map_path.exists() else None
                        ),
                        screenshot_path=raw_path if raw_path and raw_path.exists() else None,
                        screenshot_som_path=som_path if som_path and som_path.exists() else None,
                        llm_thought=llm_thought,
                        error=err,
                    )
                )

            # ---- 新 StepEvidence（合成器用）----
            ev_actions: list[ActionEvidence] = []
            for j, (a_name, a_args) in enumerate(actions):
                ie_dict = None
                if j < len(interacted):
                    ie_dict = _serialize_interacted_element(interacted[j])
                err = None
                extracted_content = None
                long_term_memory = None
                if j < len(action_results):
                    err = getattr(action_results[j], "error", None)
                    extracted_content = getattr(action_results[j], "extracted_content", None)
                    long_term_memory = getattr(action_results[j], "long_term_memory", None)
                ev_actions.append(
                    ActionEvidence(
                        name=a_name,
                        args=a_args,
                        interacted_element=ie_dict,
                        is_secret=_arg_has_secret(a_args),
                        error=err,
                        extracted_content=extracted_content,
                        long_term_memory=long_term_memory,
                    )
                )

            # state 前后 url/title：browser-use 一个 step 的 state 对应"动作执行前"的快照
            state_url_before = getattr(h.state, "url", "") or ""
            state_title_before = getattr(h.state, "title", "") or ""
            # state_after 用下一个 history item 的 state 作为近似
            if i < len(history.history):
                next_state = history.history[i].state
                state_url_after = getattr(next_state, "url", "") or ""
                state_title_after = getattr(next_state, "title", "") or ""
            else:
                state_url_after = state_url_before
                state_title_after = state_title_before

            # v0.2: 读取页面反馈文本（由 perceiver 采集落盘）
            page_feedback = None
            if page_feedback_path and page_feedback_path.exists():
                try:
                    page_feedback = page_feedback_path.read_text(encoding="utf-8").strip() or None
                except Exception:
                    page_feedback = None

            evidence_steps.append(
                StepEvidence(
                    step_index=i,
                    actions=ev_actions,
                    pre_screenshot_path=raw_path if raw_path and raw_path.exists() else None,
                    pre_screenshot_som_path=som_path if som_path and som_path.exists() else None,
                    pre_dom_summary_path=(
                        llm_dom_path if llm_dom_path and llm_dom_path.exists() else None
                    ),
                    pre_outer_html_path=(
                        outer_html_path if outer_html_path and outer_html_path.exists() else None
                    ),
                    selector_map_path=(
                        sel_map_path if sel_map_path and sel_map_path.exists() else None
                    ),
                    state_url_before=state_url_before,
                    state_title_before=state_title_before,
                    state_url_after=state_url_after,
                    state_title_after=state_title_after,
                    llm_thought=llm_thought,
                    llm_eval=llm_eval,
                    page_feedback=page_feedback,
                )
            )

        final_url = ""
        if history.history:
            final_url = history.history[-1].state.url or ""

        # ---- 落盘 evidence.json ----
        sensitive_keys = (
            _collect_sensitive_keys(sensitive_data) if sensitive_data else []
        )
        evidence = SubtaskEvidence(
            subtask_id=subtask.id,
            goal=subtask.goal,
            preconditions=list(subtask.preconditions or []),
            success_signal=subtask.verify.success_signal,
            start_url=None,  # 由 run.py 端在写入前补；这里不强求
            final_url=final_url,
            sensitive_keys=sensitive_keys,
            steps=evidence_steps,
        )
        _write_evidence_json(evidence, artifacts_dir, subtask.id)

        # ---- 真实 status：以 agent 自报的 done(success=...) 为准 ----
        # is_successful() 语义：True=agent 自己 done(success=True)；False=done(success=False)；
        # None=没 done（max_steps 跑光了）。
        # 中途 step error 不计入：browser-use 自己就会重试/自我修复，最后能 done(success=True)
        # 就说明问题已经被绕过去了，不能因为过程曲折就判 failed。
        is_ok = history.is_successful()
        if is_ok is True:
            real_status: Literal["passed", "failed"] = "passed"
            failure_reason: str | None = None
        elif is_ok is False:
            real_status = "failed"
            failure_reason = "agent reported done(success=False)"
        else:
            real_status = "failed"
            failure_reason = "agent did not finish (max_steps reached without done)"

        return ExecutionResult(
            subtask_id=subtask.id,
            status=real_status,
            steps=steps,
            final_url=final_url,
            failure_reason=failure_reason,
            effective_step_cutoff=len(steps) if steps else None,
        )
    except Exception as e:
        return ExecutionResult(
            subtask_id=subtask.id,
            status="failed",
            steps=[],
            final_url="",
            failure_reason=str(e),
            effective_step_cutoff=None,
        )


def _write_evidence_json(
    evidence: SubtaskEvidence, artifacts_dir: Path, subtask_id: str
) -> Path:
    """把 SubtaskEvidence 落盘到 artifacts/<flow>/subtasks/<TNN>/evidence.json"""
    out_dir = artifacts_dir / "subtasks" / subtask_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "evidence.json"

    # Path 字段需要转字符串才能 json 序列化
    data = json.loads(evidence.model_dump_json())
    out_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out_path