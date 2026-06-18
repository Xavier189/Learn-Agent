"""
designAgent.codegen.judge · 由 VLM 看回放结果，判定固化脚本是否真的复现了子任务
==============================================================================

不依赖 browser-use；只读 ReplayReport（含终态截图 / url / title / traceback）+
SubtaskEvidence（含 goal / success_signal）然后调一次 VLM。
"""

from __future__ import annotations

import base64
import json
import os
import re

from browser_use.llm import SystemMessage, UserMessage
from browser_use.llm.messages import (
    ContentPartImageParam,
    ContentPartTextParam,
    ImageURL,
)

from ..llm_factory import get_chat_model
from ..schemas import JudgeVerdict, ReplayReport, SubtaskEvidence

_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", flags=re.MULTILINE)


def _get_vlm_model():
    vlm_model = os.getenv("DASHSCOPE_VLM_MODEL") or None
    return get_chat_model(
        model=vlm_model,
        temperature=0.0,
        dont_force_structured_output=True,
        add_schema_to_system_prompt=True,
    )


async def judge_replay(
    *,
    evidence: SubtaskEvidence,
    report: ReplayReport,
) -> JudgeVerdict:
    """裁判一份回放是否成功复现了子任务。

    判定原则：
      1. 如果 report.run_succeeded == False（脚本本身抛异常） → 直接 fail
      2. 否则 VLM 看终态截图 + URL/Title，对照 goal + success_signal 判定
    """
    if not report.run_succeeded:
        return JudgeVerdict(
            passed=False,
            reason=f"脚本运行抛异常 → {(report.traceback or '').splitlines()[0][:200]}",
        )

    try:
        llm = _get_vlm_model()
        messages = _build_messages(evidence, report)
        resp = await llm.ainvoke(messages)
    except Exception as e:
        return JudgeVerdict(passed=False, reason=f"vlm invoke error: {e}")

    raw = (resp.completion or "").strip()
    return _parse_verdict(raw)


def _build_messages(evidence: SubtaskEvidence, report: ReplayReport):
    success_signal = (evidence.success_signal or "").strip()

    system_prompt = (
        "你是一个浏览器自动化固化脚本的回放裁判。\n"
        "用户给你一个子任务（goal + success_signal），以及『一段不依赖任何 LLM 的"
        "固化 Playwright 脚本』在干净沙箱里跑完之后的终态（URL / Title / 截图）。\n"
        "请判断：这段脚本是否真的把页面带到了『达成 goal/success_signal』的状态？\n\n"
        "判定原则：\n"
        "1. 以 goal 为最高准则；success_signal 是参考性的人类描述，可以语义等价。\n"
        "2. 优先以截图为权威证据；URL / Title 只作辅助。\n"
        "3. success_signal 为空时，仅根据 goal 与画面状态裁决。\n"
        "4. 即使脚本『看起来跑完了』，但截图显示页面其实没有抵达目标态（比如还停在登录页、"
        "比如出现了 error toast）→ 判 false。\n"
        "5. 不要因为缺少某个具体文字 / 按钮就轻易判 false——只要画面整体已经处于子任务"
        "期望的状态即可。\n\n"
        "仅返回 JSON，不要 markdown 围栏，不要解释：\n"
        '{"passed": true/false, "reason": "<=80字中文，说明依据"}'
    )

    user_text_parts = [
        f"子任务 ID: {evidence.subtask_id}",
        f"子任务目标 (goal): {evidence.goal}",
    ]
    if evidence.preconditions:
        user_text_parts.append(
            "前置条件: " + "; ".join(evidence.preconditions)
        )
    if success_signal:
        user_text_parts.append(f"完成信号 (success_signal，参考用): {success_signal}")
    else:
        user_text_parts.append(
            "完成信号: 未指定 → 仅根据 goal 与终态裁决。"
        )
    user_text_parts.extend(
        [
            "",
            "—— 沙箱回放终态 ——",
            f"final_url  : {report.final_url}",
            f"final_title: {report.final_title}",
            f"用时       : {report.duration_seconds:.1f}s",
            "",
            "请判断：这次脚本回放的终态是否表明子任务已经达成？只返回 JSON。",
        ]
    )
    user_text = "\n".join(user_text_parts)

    content_parts: list[ContentPartTextParam | ContentPartImageParam] = [
        ContentPartTextParam(text=user_text)
    ]

    if report.final_screenshot_path and report.final_screenshot_path.exists():
        try:
            data = report.final_screenshot_path.read_bytes()
            b64 = base64.b64encode(data).decode("ascii")
            content_parts.append(
                ContentPartImageParam(
                    image_url=ImageURL(
                        url=f"data:image/png;base64,{b64}",
                        media_type="image/png",
                    )
                )
            )
        except Exception:
            pass

    return [
        SystemMessage(content=system_prompt),
        UserMessage(content=content_parts),
    ]


def _parse_verdict(raw: str) -> JudgeVerdict:
    if not raw:
        return JudgeVerdict(passed=False, reason="vlm empty response")

    text = _JSON_FENCE_RE.sub("", raw.strip()).strip()
    json_text = _extract_first_json(text)
    try:
        data = json.loads(json_text)
    except Exception:
        return JudgeVerdict(passed=False, reason=f"vlm non-json response: {raw[:200]}")

    return JudgeVerdict(
        passed=bool(data.get("passed", False)),
        reason=str(data.get("reason", "")).strip(),
    )


def _extract_first_json(text: str) -> str:
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                return text[start : i + 1]
    return text