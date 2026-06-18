"""
E00 · 语义 → DOM 反查器（纯规则、零 LLM）
=========================================

输入  = (Sample, target_definition_from targets.py)
输出  = (matched_index | None, hit_layer, debug_info)

  hit_layer ∈ {"serialized", "ax", "raw", None}
    serialized = 仅靠简化 DOM 的 attributes 即可命中（理想情况）
    ax         = 简化 attrs 不够，靠 ax_name/ax_role 命中（A 级容错）
    raw        = 简化层完全丢失，必须看 raw_attrs（信息丢失实锤）
    None       = 完全找不到

这个分层就是 E00 报告里的"信息丢失实锤"——hit_layer="raw" 的越多，
说明 browser-use 默认的简化 DOM 越不够用。
"""

from __future__ import annotations

import re
from typing import Any

from .schemas import ElementRecord, Sample


def _match_attr(value: str | None, rule: dict[str, Any]) -> bool:
    if value is None:
        return False
    v = str(value)
    if "equals" in rule:
        return v == rule["equals"]
    if "contains" in rule:
        return rule["contains"] in v
    if "regex" in rule:
        try:
            return re.search(rule["regex"], v) is not None
        except re.error:
            return False
    return False


def _any_hint_hits(
    attrs: dict[str, Any], hints: list[tuple[str, dict]], allowed_keys: set[str] | None = None
) -> str | None:
    """OR 语义：任一 hint 命中即算命中，返回命中的 attr_key；都不中返回 None。
    allowed_keys 限定本层能看到哪些 attr（例如 ax 层只看 ax_*）。"""
    for attr_key, rule in hints:
        if allowed_keys is not None and attr_key not in allowed_keys:
            continue
        if _match_attr(attrs.get(attr_key), rule):
            return attr_key
    return None


def _build_ax_attrs(elem: ElementRecord) -> dict[str, Any]:
    return {"ax_name": elem.ax_name or "", "ax_role": elem.ax_role or ""}


def locate_one(
    sample: Sample,
    target: dict[str, Any],
) -> tuple[int | None, str | None, dict[str, Any]]:
    """对单个 target 返回 (index, layer, debug)

    三层分流（OR 语义）：
      serialized: hint 直接匹配 serialized_attrs
      ax        : hint 中的 ax_name / ax_role 匹配 ax 通道
      raw       : hint 匹配 raw_attrs（简化层丢的才靠它）
    优先级 serialized > ax > raw。
    """
    must_tag = target.get("must_match_tag", "").lower()
    hints = target.get("match_hints", [])

    serialized_hits: list[tuple[ElementRecord, str]] = []
    ax_hits: list[tuple[ElementRecord, str]] = []
    raw_hits: list[tuple[ElementRecord, str]] = []

    ax_keys = {"ax_name", "ax_role"}

    for e in sample.elements:
        if must_tag and e.tag.lower() != must_tag:
            continue
        if not hints:
            continue

        # Layer-1 : 简化 DOM（只看非 ax_* 的 hint）
        hit_key = _any_hint_hits(
            e.serialized_attrs, hints,
            allowed_keys={k for k, _ in hints if k not in ax_keys},
        )
        if hit_key:
            serialized_hits.append((e, hit_key))
            continue

        # Layer-2 : ax（只看 ax_* 的 hint）
        hit_key = _any_hint_hits(_build_ax_attrs(e), hints, allowed_keys=ax_keys)
        if hit_key:
            ax_hits.append((e, hit_key))
            continue

        # Layer-3 : 原始 HTML
        hit_key = _any_hint_hits(
            e.raw_attrs, hints,
            allowed_keys={k for k, _ in hints if k not in ax_keys},
        )
        if hit_key:
            raw_hits.append((e, hit_key))

    debug = {
        "serialized_count": len(serialized_hits),
        "ax_count": len(ax_hits),
        "raw_count": len(raw_hits),
        "serialized_keys": [k for _, k in serialized_hits],
        "ax_keys": [k for _, k in ax_hits],
        "raw_keys": [k for _, k in raw_hits],
    }
    # 从 tuple 解包为 ElementRecord 以保持下游兼容
    serialized_elems = [e for e, _ in serialized_hits]
    ax_elems = [e for e, _ in ax_hits]
    raw_elems = [e for e, _ in raw_hits]
    if serialized_elems:
        return serialized_elems[0].index, "serialized", debug
    if ax_elems:
        return ax_elems[0].index, "ax", debug
    if raw_elems:
        return raw_elems[0].index, "raw", debug
    return None, None, debug


def locate_all(
    sample: Sample,
    targets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """对一组 target 批量定位，返回结构化结果（给 analyze.coverage 用）"""
    results = []
    for t in targets:
        idx, layer, dbg = locate_one(sample, t)
        results.append(
            {
                "semantic_label": t["semantic_label"],
                "matched_index": idx,
                "hit_layer": layer,
                "must_match_tag": t.get("must_match_tag"),
                "debug": dbg,
            }
        )
    return results