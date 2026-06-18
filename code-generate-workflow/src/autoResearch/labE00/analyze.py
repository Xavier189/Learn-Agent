"""
E00 · 三大分析指标
=====================

1) coverage      —— 关键控件命中率（来自 locator）
2) stability     —— 同页两次抓取的 stable_hash / xpath / index 一致率
3) info_loss     —— 简化 attrs vs 原始 attrs 的差集（class/src/style/data-* 是否被丢）
4) semantic_hit  —— 命中分层统计（serialized / ax / raw / miss）

每个函数返回 schemas.py 里对应的 Pydantic 模型。
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from .locator import locate_all
from .schemas import (
    CoverageResult,
    InfoLossResult,
    Sample,
    SemanticHitResult,
    StabilityResult,
)

# 简化层 serializer 默认会丢的"决定性"属性（来自 dom/serializer/clickable_elements.py）
CRITICAL_ATTRS = ("class", "src", "style", "href", "onclick")


# ---------------------------------------------------------------------------
# 1. coverage & semantic hit  (一次跑出来，俩报告共享 locate_all 结果)
# ---------------------------------------------------------------------------

def analyze_coverage_and_hit(
    sample: Sample, targets: list[dict[str, Any]]
) -> tuple[CoverageResult, SemanticHitResult]:
    locate_results = locate_all(sample, targets)

    total = len(locate_results)
    hits = [r for r in locate_results if r["matched_index"] is not None]
    miss = [r["semantic_label"] for r in locate_results if r["matched_index"] is None]

    layer_counter = Counter(r["hit_layer"] or "miss" for r in locate_results)

    coverage = CoverageResult(
        page_name=sample.meta.name,
        run=sample.meta.run,
        total_targets=total,
        hit_count=len(hits),
        hit_rate=round(len(hits) / total, 4) if total else 0.0,
        missed_labels=miss,
        details=locate_results,
    )

    hit = SemanticHitResult(
        page_name=sample.meta.name,
        run=sample.meta.run,
        serialized=layer_counter.get("serialized", 0),
        ax=layer_counter.get("ax", 0),
        raw=layer_counter.get("raw", 0),
        miss=layer_counter.get("miss", 0),
    )
    return coverage, hit


# ---------------------------------------------------------------------------
# 2. stability  (同一 page_name 的 run=1 vs run=2)
# ---------------------------------------------------------------------------

def analyze_stability(s1: Sample, s2: Sample) -> StabilityResult:
    assert s1.meta.name == s2.meta.name, "stability 必须同 page"

    def _by_xpath(s: Sample) -> dict[str, Any]:
        return {e.xpath: e for e in s.elements if e.xpath}

    m1, m2 = _by_xpath(s1), _by_xpath(s2)
    common_xpaths = set(m1) & set(m2)
    union_xpaths = set(m1) | set(m2)

    stable_hash_match = sum(
        1
        for xp in common_xpaths
        if m1[xp].stable_hash and m1[xp].stable_hash == m2[xp].stable_hash
    )
    index_match = sum(1 for xp in common_xpaths if m1[xp].index == m2[xp].index)

    return StabilityResult(
        page_name=s1.meta.name,
        run_a=s1.meta.run,
        run_b=s2.meta.run,
        elements_a=len(s1.elements),
        elements_b=len(s2.elements),
        xpath_overlap=round(len(common_xpaths) / len(union_xpaths), 4)
        if union_xpaths
        else 0.0,
        stable_hash_consistency=round(stable_hash_match / len(common_xpaths), 4)
        if common_xpaths
        else 0.0,
        index_consistency=round(index_match / len(common_xpaths), 4)
        if common_xpaths
        else 0.0,
    )


# ---------------------------------------------------------------------------
# 3. info_loss  (单 sample 内的属性差集统计)
# ---------------------------------------------------------------------------

def analyze_info_loss(sample: Sample) -> InfoLossResult:
    n_total = len(sample.elements)
    n_lost_any = 0
    lost_attr_keys: Counter = Counter()
    critical_lost: dict[str, int] = {k: 0 for k in CRITICAL_ATTRS}

    for e in sample.elements:
        raw_keys = set(e.raw_attrs.keys())
        ser_keys = set(e.serialized_attrs.keys())
        diff = raw_keys - ser_keys
        if diff:
            n_lost_any += 1
            for k in diff:
                lost_attr_keys[k] += 1
                if k in critical_lost:
                    critical_lost[k] += 1

    return InfoLossResult(
        page_name=sample.meta.name,
        run=sample.meta.run,
        elements_total=n_total,
        elements_with_loss=n_lost_any,
        loss_ratio=round(n_lost_any / n_total, 4) if n_total else 0.0,
        top_lost_attrs=lost_attr_keys.most_common(15),
        critical_lost=critical_lost,
    )


# ---------------------------------------------------------------------------
# 4. 验收判定
# ---------------------------------------------------------------------------

def evaluate_pass(
    coverages: list[CoverageResult],
    stabilities: list[StabilityResult],
    hits: list[SemanticHitResult],
    core_three_required_pages: list[str],
) -> tuple[bool, list[str]]:
    """对照 README §验收阈值 检查每条 G-A0 子项"""
    failed = []

    # A1: 每页关键控件命中率 ≥ 0.9
    for c in coverages:
        if c.hit_rate < 0.9:
            failed.append(f"A1[{c.page_name}/run{c.run}] coverage {c.hit_rate} < 0.9")

    # A2: CORE_THREE 必须在 login/login_filled 上 100% 命中
    from .targets import CORE_THREE

    for c in coverages:
        if c.page_name not in core_three_required_pages:
            continue
        for label in CORE_THREE:
            d = next((x for x in c.details if x["semantic_label"] == label), None)
            if not d or d["matched_index"] is None:
                failed.append(f"A2[{c.page_name}/run{c.run}] CORE 缺 {label}")

    # A3: stability xpath_overlap ≥ 0.95
    for s in stabilities:
        if s.xpath_overlap < 0.95:
            failed.append(f"A3[{s.page_name}] xpath_overlap {s.xpath_overlap} < 0.95")

    return (len(failed) == 0), failed