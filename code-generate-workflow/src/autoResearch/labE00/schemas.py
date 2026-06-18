"""
E00 · Pydantic 契约
=====================

一份 Sample = 对"一次页面状态"的一次采样。
两次 Sample 用于跨步稳定性对比。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


# ---------- 元素级 ----------


class ElementRecord(BaseModel):
    """单个交互控件的多通道快照。"""

    index: int                              # browser-use 给 LLM 的 [N]
    tag: str                                # INPUT / BUTTON / IMG ...
    xpath: str | None = None
    stable_hash: int | None = None
    element_hash: int | None = None

    # 简化 DOM 层（browser-use 默认）
    serialized_attrs: dict[str, Any] = Field(default_factory=dict)
    ax_name: str | None = None
    ax_role: str | None = None

    # 原始 HTML 层（CDP.DOM.getOuterHTML 解析）
    raw_attrs: dict[str, str] = Field(default_factory=dict)
    raw_outer_html_snippet: str | None = None

    # 视觉层
    bbox: dict[str, float] | None = None    # {x,y,width,height}

    # 衍生字段（locator 填充）
    semantic_label: str | None = None
    semantic_confidence: float | None = None


# ---------- 页面级 ----------


class PageMeta(BaseModel):
    name: str                               # "login" / "login_filled" / ...
    run: int                                # 1 或 2
    url: str
    title: str
    viewport: dict[str, int]                # {width, height} 物理像素（截图尺寸）
    css_viewport: dict[str, int] = Field(default_factory=lambda: {"width": 0, "height": 0})  # CSS 逻辑像素
    device_pixel_ratio: float = 1.0         # 物理/CSS，真实值（CDP 查询得到，不靠启发式）
    capture_duration_ms: float
    screenshot_path: str
    outer_html_path: str
    ax_tree_path: str
    llm_dom_path: str
    selector_map_path: str


class Sample(BaseModel):
    meta: PageMeta
    elements: list[ElementRecord]
    llm_dom: str                            # 简化 DOM 原文（调试用）


# ---------- 指标级 ----------


class CoverageResult(BaseModel):
    """关键控件命中率（基于 targets.py + locator）。"""

    page_name: str
    run: int
    total_targets: int
    hit_count: int
    hit_rate: float
    missed_labels: list[str] = Field(default_factory=list)
    details: list[dict[str, Any]] = Field(default_factory=list)


class StabilityResult(BaseModel):
    """同 page 两次抓取的稳定性。"""

    page_name: str
    run_a: int
    run_b: int
    elements_a: int
    elements_b: int
    xpath_overlap: float                    # |A∩B| / |A∪B|（按 xpath）
    stable_hash_consistency: float          # 公共 xpath 中 stable_hash 相同的占比
    index_consistency: float                # 公共 xpath 中 [index] 不变的占比


class InfoLossResult(BaseModel):
    """简化 attrs vs 原始 attrs 的差集。"""

    page_name: str
    run: int
    elements_total: int
    elements_with_loss: int
    loss_ratio: float                       # 至少丢失 1 个属性的元素占比
    top_lost_attrs: list[tuple[str, int]] = Field(default_factory=list)
    critical_lost: dict[str, int] = Field(default_factory=dict)  # class/src/style/...


class SemanticHitResult(BaseModel):
    """命中分层统计（per page/run）。"""

    page_name: str
    run: int
    serialized: int                         # 简化 DOM 即可命中
    ax: int                                 # 退化到 ax_name/role 才中
    raw: int                                # 必须看原始 HTML 才中（信息丢失实锤）
    miss: int                               # 完全找不到


class E00Report(BaseModel):
    run_id: str
    coverages: list[CoverageResult]
    stabilities: list[StabilityResult]
    info_losses: list[InfoLossResult]
    semantic_hits: list[SemanticHitResult]
    passed: bool
    failed_criteria: list[str] = Field(default_factory=list)