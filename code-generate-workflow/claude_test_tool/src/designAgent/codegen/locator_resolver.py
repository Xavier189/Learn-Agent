"""
designAgent.codegen.locator_resolver · SoM 编号 → Playwright locator
=====================================================================

对应 DESIGN.md §2.4 + §4.3 step2。

决议优先级（高 → 低）：
  P1  AX role + name      -> page.get_by_role("button", name="登录")
  P2  可见文本             -> page.get_by_text("登录")
  P3  placeholder          -> page.get_by_placeholder("用户名")
  P4  label                -> page.get_by_label("密码")
  P5  id / data-testid     -> page.locator("#username") / page.get_by_test_id(...)
  P6  xpath fallback       -> page.locator("xpath=...") + # TODO 注释
"""

from __future__ import annotations

from typing import Any

from ..schemas import Confidence, LocatorDecision


def resolve_locator(
    *,
    step_index: int,
    som_index: int,
    element_record: dict[str, Any],
) -> LocatorDecision:
    """根据 selector_map 里的一条 ElementRecord（dict 形态）选最稳的 locator。

    element_record 的来源：autoResearch/labE00/schemas.ElementRecord.model_dump()
    关键字段：
        tag, ax_role, ax_name,
        serialized_attrs: {placeholder, id, data-testid, type, ...}
        raw_attrs: 同上但从 outer_html 抽的，更全
        xpath

    Returns
    -------
    LocatorDecision，confidence 按规则：
        P1/P2 -> high
        P3/P4/P5 -> medium
        P6 -> low

    TODO(v0.1)
    ----------
    按优先级依次尝试，第一条命中的就返回。
    每条都要写清 reasoning 便于 debug。
    """

    tag = (element_record.get("tag") or "").lower()
    ax_role = element_record.get("ax_role")
    ax_name = element_record.get("ax_name")
    attrs = {**(element_record.get("serialized_attrs") or {}),
             **(element_record.get("raw_attrs") or {})}
    xpath = element_record.get("xpath")

    def _dec(locator: str, conf: Confidence, reason: str, label: str | None = None):
        return LocatorDecision(
            step_index=step_index,
            element_index_in_som=som_index,
            chosen_locator=locator,
            fallback_xpath=f"xpath={xpath}" if xpath else None,
            confidence=conf,
            reasoning=reason,
            semantic_label=label,
        )

    # P1 AX role + name
    if ax_role and ax_name and len(ax_name.strip()) <= 30:
        loc = f'page.get_by_role("{ax_role}", name="{ax_name.strip()}")'
        return _dec(loc, "high", "AX role+name", label=ax_name)

    # P3 placeholder
    ph = attrs.get("placeholder")
    if ph:
        return _dec(f'page.get_by_placeholder("{ph}")', "medium", "placeholder", label=ph)

    # P5 id
    _id = attrs.get("id")
    if _id and not _id.startswith(("radix", "headlessui")):  # 过滤常见自动 id
        return _dec(f'page.locator("#{_id}")', "medium", "static id", label=_id)

    # P5 data-testid
    testid = attrs.get("data-testid")
    if testid:
        return _dec(f'page.get_by_test_id("{testid}")', "medium", "data-testid", label=testid)

    # P6 xpath fallback
    if xpath:
        return _dec(
            f'page.locator("xpath={xpath}")',
            "low",
            "fallback to xpath; TODO 加固",
            label=tag or None,
        )

    raise ValueError(
        f"无法为 step={step_index} som_index={som_index} 决议 locator（信息太少）"
    )