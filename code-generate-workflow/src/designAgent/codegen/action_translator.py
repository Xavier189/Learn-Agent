"""
designAgent.codegen.action_translator · browser-use action → Playwright 代码行
==============================================================================

对应 DESIGN.md §4.3 step3。

browser-use 常见 action（见 browser_use/controller、agent/service）：
  click_element_by_index(index)
  input_text(index, text)
  scroll(direction, pixels?)  / scroll_into_view
  go_to_url(url)
  go_back / go_forward / refresh
  wait(seconds)
  done(success, text)
  extract_content(...)   ← 本 codegen 不翻译，属于观察类

翻译原则：
  - 每个 action 翻译为 1-N 行 Python。
  - 用 LocatorDecision.chosen_locator 作为目标 locator。
  - 输出字符串**不缩进**；由 flow_writer 负责包到函数体内。
"""

from __future__ import annotations

from ..schemas import LocatorDecision, StepRecord


def translate_action(
    step: StepRecord,
    decision: LocatorDecision | None,
) -> list[str]:
    """翻译一条 StepRecord 到 Playwright 代码行数组（不含函数头）。

    Parameters
    ----------
    step      : 一步的记录
    decision  : 对应的 locator 决议；如果 action 不需要 locator（go_to_url 等），传 None

    Returns
    -------
    list[str] : 代码行（不以 \\n 结尾，不含缩进）

    TODO(v0.1)
    ----------
    按 action_name 分派实现；未知 action 留 "# TODO: unsupported action: xxx"。
    """

    name = step.action_name
    args = step.action_args or {}
    lines: list[str] = []

    if decision and decision.semantic_label:
        lines.append(f"# target: {decision.semantic_label}  ({decision.reasoning})")

    if name == "go_to_url":
        url = args.get("url", "")
        lines.append(f'await page.goto({url!r}, wait_until="domcontentloaded")')

    elif name == "click_element_by_index":
        assert decision, "click 需要 LocatorDecision"
        lines.append(f"await {decision.chosen_locator}.click()")

    elif name == "input_text":
        assert decision, "input 需要 LocatorDecision"
        text = args.get("text", "")
        lines.append(f"await {decision.chosen_locator}.fill({text!r})")

    elif name in ("scroll", "scroll_down", "scroll_up"):
        direction = args.get("direction", "down")
        pixels = int(args.get("pixels", 500))
        dy = pixels if direction == "down" else -pixels
        lines.append(f"await page.mouse.wheel(0, {dy})")

    elif name == "wait":
        sec = float(args.get("seconds", 1))
        lines.append(f"await asyncio.sleep({sec})")

    elif name == "done":
        lines.append(f"# ✓ subtask done (success={args.get('success', True)})")

    else:
        lines.append(f"# TODO: unsupported action: {name}  args={args}")

    return lines