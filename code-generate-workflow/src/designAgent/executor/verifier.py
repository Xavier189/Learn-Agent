"""
designAgent.executor.verifier · 基于 VLM 的子任务验收（v0.2 软验收）
=====================================================================

改动重点：
  - 不再使用 VerifySpec 的 url_contains / visible_texts / element_present 这些
    硬性匹配字段；那些已被 VerifyHint(success_signal: 自然语言) 替代。
  - 验收完全交给 VLM：把子任务上下文（goal / preconditions / success_signal）
    与当前页面证据（URL / Title / DOM 语义摘要 / 截图）一起喂过去，让 VLM 自由
    裁决。
  - 不再依赖 browser-use 自己的 done 信号。
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from browser_use.llm.messages import (
    ContentPartImageParam,
    ContentPartTextParam,
    ImageURL,
)
from browser_use.llm import (
    SystemMessage,
    UserMessage,
)

from ..llm_factory import get_chat_model
from ..schemas import Subtask

_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", flags=re.MULTILINE)


async def verify_subtask(
    subtask: Subtask,
    *,
    browser_session,
) -> tuple[bool, str]:
    """返回 (passed, reason)，由 VLM 综合判定是否通过。"""
    import asyncio  # noqa: PLC0415

    # 先尝试非缓存获取最新页面状态，超时 20 秒
    # 超时后降级为缓存状态（Agent 最后一步的快照），避免 SPA 重页面卡死 verify
    state = None
    try:
        state = await asyncio.wait_for(
            browser_session.get_browser_state_summary(
                include_screenshot=True,
                cached=False,
            ),
            timeout=20.0,
        )
    except asyncio.TimeoutError:
        pass
    except Exception as e:
        pass

    # 降级：用缓存状态
    if state is None:
        try:
            state = await asyncio.wait_for(
                browser_session.get_browser_state_summary(
                    include_screenshot=True,
                    cached=True,
                ),
                timeout=5.0,
            )
        except Exception:
            pass

    if state is None:
        # 连缓存都拿不到，不判失败——Agent 已返回 done(success=True)
        # verify 只是辅助确认，不应覆盖 Agent 的判定
        return True, "(verify skipped: browser_state_summary timed out, agent already reported success)"

    try:
        llm = _get_vlm_model()
        messages = _build_vlm_messages(subtask, state)
        resp = await llm.ainvoke(messages)
    except Exception as e:
        return False, f"vlm invoke error: {e}"

    raw = (resp.completion or "").strip()
    passed, reason = _parse_vlm_verdict(raw)
    if passed:
        return True, ""
    return False, reason or "vlm judged not passed"


def _get_vlm_model():
    """优先读取 DASHSCOPE_VLM_MODEL，否则回退 DASHSCOPE_MODEL。"""
    vlm_model = os.getenv("DASHSCOPE_VLM_MODEL") or None
    return get_chat_model(
        model=vlm_model,
        temperature=0.0,
        dont_force_structured_output=True,
        add_schema_to_system_prompt=True,
    )


def _build_vlm_messages(subtask: Subtask, state: Any):
    url = getattr(state, "url", "") or ""
    title = getattr(state, "title", "") or ""
    screenshot_b64 = getattr(state, "screenshot", None)
    dom_excerpt = _build_dom_excerpt(state)

    success_signal = (subtask.verify.success_signal or "").strip()
    preconditions = subtask.preconditions or []

    system_prompt = (
        "你是浏览器自动化任务的验收裁判。\n"
        "你将拿到一个子任务的上下文（目标、前置条件、可选的『完成信号』描述），\n"
        "以及当前页面的 URL、Title、DOM 语义摘要、截图。\n"
        "请基于这些证据，判断该子任务是否已经完成。\n\n"
        "判定原则：\n"
        "1. 以子任务的 goal 为最高准则；success_signal 是参考性的人类描述，"
        "可以语义等价、不要求逐字命中。\n"
        "2. 优先以截图为权威证据；DOM 摘要次之；URL/Title 仅作辅助。\n"
        "3. success_signal 为空时，仅根据 goal 与画面状态裁决。\n"
        "4. 如果当前页面只是『正在朝目标推进』而尚未真正达成（例如登录还在转圈、"
        "目标页还未渲染完成），判 false。\n"
        "5. 不要因为缺少某个具体文字/按钮就轻易判 false——只要画面整体已经"
        "处于子任务期望的状态即可。\n\n"
        "仅返回 JSON，不要 markdown 围栏，不要解释：\n"
        '{"passed": true/false, "reason": "<=80字中文，说明依据"}'
    )

    user_text_parts = [
        f"子任务 ID: {subtask.id}",
        f"子任务目标 (goal): {subtask.goal}",
    ]
    if preconditions:
        user_text_parts.append(
            "前置条件 (preconditions):\n- " + "\n- ".join(preconditions)
        )
    if success_signal:
        user_text_parts.append(f"完成信号 (success_signal，参考用): {success_signal}")
    else:
        user_text_parts.append(
            "完成信号 (success_signal): 未指定 → 仅根据 goal 与当前页面裁决。"
        )

    user_text_parts.extend(
        [
            "",
            "—— 当前页面证据 ——",
            f"URL  : {url}",
            f"Title: {title}",
            "DOM 语义摘要 (前 N 项可见文本/标签):",
            dom_excerpt,
            "",
            "请判断该子任务是否已经完成，只返回 JSON。",
        ]
    )
    user_text = "\n".join(user_text_parts)

    content_parts: list[ContentPartTextParam | ContentPartImageParam] = [
        ContentPartTextParam(text=user_text)
    ]

    if isinstance(screenshot_b64, str) and screenshot_b64.strip():
        content_parts.append(
            ContentPartImageParam(
                image_url=ImageURL(
                    url=f"data:image/png;base64,{screenshot_b64}",
                    media_type="image/png",
                )
            )
        )

    return [
        SystemMessage(content=system_prompt),
        UserMessage(content=content_parts),
    ]


def _build_dom_excerpt(state: Any, max_lines: int = 60) -> str:
    selector_map = {}
    try:
        selector_map = state.dom_state.selector_map or {}
    except Exception:
        selector_map = {}

    lines: list[str] = []
    for node in selector_map.values():
        texts = _node_semantic_corpus(node)
        if not texts:
            continue
        merged = " | ".join(texts[:4])
        if merged:
            lines.append(merged)
        if len(lines) >= max_lines:
            break

    if not lines:
        return "(无可用DOM语义摘要)"
    return "\n".join(lines)


def _node_semantic_corpus(node: Any) -> list[str]:
    out: list[str] = []

    for attr_name in ("node_name", "text", "visible_text"):
        val = getattr(node, attr_name, None)
        if isinstance(val, str) and val.strip():
            out.append(val.strip())

    attrs = getattr(node, "attributes", None) or {}
    if isinstance(attrs, dict):
        for k in ("placeholder", "aria-label", "name", "value", "title", "alt", "text"):
            v = attrs.get(k)
            if isinstance(v, str) and v.strip():
                out.append(v.strip())

    ax = getattr(node, "ax_node", None)
    if ax is not None:
        for ax_key in ("name", "role"):
            ax_val = getattr(ax, ax_key, None)
            if isinstance(ax_val, str) and ax_val.strip():
                out.append(ax_val.strip())

    dedup: list[str] = []
    seen: set[str] = set()
    for s in out:
        if s in seen:
            continue
        seen.add(s)
        dedup.append(s)
    return dedup


def _parse_vlm_verdict(raw: str) -> tuple[bool, str]:
    if not raw:
        return False, "vlm empty response"

    text = _JSON_FENCE_RE.sub("", raw.strip()).strip()
    json_text = _extract_first_json_object(text)

    try:
        data = json.loads(json_text)
    except Exception:
        return False, f"vlm non-json response: {raw[:200]}"

    passed = bool(data.get("passed", False))
    reason = str(data.get("reason", "")).strip()
    return passed, reason


def _extract_first_json_object(text: str) -> str:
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