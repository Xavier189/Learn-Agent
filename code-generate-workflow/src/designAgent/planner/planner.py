"""
designAgent.planner · NL → Plan
================================

实现 DESIGN.md §4.1：
  user_prompt + start_url
    → 调 LLM（system_prompt 在 prompts/planner_system.md）
    → 解析返回的 JSON
    → Pydantic 校验成 Plan
    → 校验：subtasks 非空、每个 verify 至少一项非空

日志友好：失败时把 LLM 原始返回也打出来。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from ..llm_factory import get_chat_model
from ..schemas import Plan, Subtask, VerifyHint

PROMPT_DIR = Path(__file__).parent / "prompts"
PLANNER_SYSTEM_PATH = PROMPT_DIR / "planner_system.md"

logger = logging.getLogger(__name__)


def _load_system_prompt() -> str:
    if not PLANNER_SYSTEM_PATH.exists():
        raise FileNotFoundError(f"找不到 system prompt: {PLANNER_SYSTEM_PATH}")
    return PLANNER_SYSTEM_PATH.read_text(encoding="utf-8")


_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", flags=re.MULTILINE)


def _strip_json_fences(text: str) -> str:
    """LLM 经常把 JSON 包在 ``` 围栏里——剥掉。"""
    return _FENCE_RE.sub("", text.strip()).strip()


def _extract_first_json_object(text: str) -> str:
    """从一坨字符里挖出第一个 `{...}` JSON 对象，忽略前后噪音。"""
    text = _strip_json_fences(text)
    # 简单括号配对（不考虑字符串内部的 {} 因为 JSON 里 { 字符必须转义为 \u007b）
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
    return text  # 兜底，让 json.loads 自己报错


def _validate_plan(plan: Plan) -> None:
    if not plan.subtasks:
        raise ValueError("Plan 至少要有一个 subtask")
    # v0.2：不再要求 verify 字段非空——验收完全交给 VLM 看截图+goal 自行判定。
    # success_signal 为空时 verifier 会回退到只看 goal。


def plan_from_prompt(
    user_prompt: str,
    *,
    flow_id: str,
    start_url: str | None = None,
    model: str | None = None,
    temperature: float = 0.0,
) -> Plan:
    """同步入口：把用户 NL prompt 转成 Plan。"""
    return asyncio.run(
        _plan_from_prompt_async(
            user_prompt,
            flow_id=flow_id,
            start_url=start_url,
            model=model,
            temperature=temperature,
        )
    )


async def aplan_from_prompt(
    user_prompt: str,
    *,
    flow_id: str,
    start_url: str | None = None,
    model: str | None = None,
    temperature: float = 0.0,
) -> Plan:
    """异步入口（推荐在 run.py 的 async 流程中使用）。"""
    return await _plan_from_prompt_async(
        user_prompt,
        flow_id=flow_id,
        start_url=start_url,
        model=model,
        temperature=temperature,
    )


async def _plan_from_prompt_async(
    user_prompt: str,
    *,
    flow_id: str,
    start_url: str | None,
    model: str | None,
    temperature: float,
) -> Plan:
    from browser_use.llm import SystemMessage, UserMessage  # noqa: PLC0415

    system_text = _load_system_prompt()
    user_text = (
        f"flow_id   : {flow_id}\n"
        f"start_url : {start_url if start_url else 'null'}\n"
        f"user_prompt: {user_prompt}"
    )

    llm = get_chat_model(model=model, temperature=temperature, max_completion_tokens=8192)
    logger.info("planner ainvoke model=%s max_completion_tokens=%s", llm.model, llm.max_completion_tokens)

    resp = await llm.ainvoke(
        [
            SystemMessage(content=system_text),
            UserMessage(content=user_text),
        ]
    )
    raw = (resp.completion or "").strip()
    logger.info("planner resp: stop_reason=%s, usage=%s, raw_len=%d", resp.stop_reason, resp.usage, len(raw))
    if len(raw) > 0:
        logger.info("planner raw (first 200): %s", raw[:200])
    if not raw:
        raise RuntimeError("planner LLM 返回为空")

    json_text = _extract_first_json_object(raw)
    try:
        data = json.loads(json_text)
    except json.JSONDecodeError as e:
        raise RuntimeError(
            f"planner LLM 返回不是合法 JSON：{e}\n----RAW----\n{raw}\n-----------"
        ) from e

    # 强制回填关键字段，防止 LLM 篡改
    data["flow_id"] = flow_id
    data["user_prompt"] = user_prompt
    if start_url is not None:
        data["start_url"] = start_url

    try:
        plan = Plan.model_validate(data)
    except ValidationError as e:
        raise RuntimeError(
            f"planner 输出未通过 schema 校验：{e}\n----RAW----\n{raw}\n-----------"
        ) from e

    _validate_plan(plan)
    plan.created_at = datetime.utcnow()
    return plan


def dummy_plan(user_prompt: str, flow_id: str, start_url: str | None = None) -> Plan:
    """仅供脚手架/联调用的假 Plan。生产链路禁止使用。"""
    return Plan(
        flow_id=flow_id,
        user_prompt=user_prompt,
        start_url=start_url,
        created_at=datetime.utcnow(),
        subtasks=[
            Subtask(
                id="T01",
                goal="<dummy>",
                verify=VerifyHint(success_signal="dummy 任务，永远为真"),
            ),
        ],
    )