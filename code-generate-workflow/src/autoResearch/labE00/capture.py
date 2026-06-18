"""
E00 · 采样器
==============

一次 capture() 调用：
  输入  = (BrowserSession, page_name, run_index, out_dir)
  输出  = Sample（持久化到 out_dir/）

落盘 5 份东西：
  - llm_dom.txt          browser-use 给 LLM 看的简化 DOM
  - selector_map.json    每个 [index] 的 xpath/属性/bbox
  - outer_html.html      CDP.DOM.getOuterHTML 拿的当前 document 全量 HTML
  - ax_tree.json         CDP.Accessibility.getFullAXTree
  - screenshot.png       CDP.Page.captureScreenshot
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

# sys.path 注入由外层 run.py 负责
from browser_use import BrowserSession
from browser_use.browser.views import BrowserStateSummary

from .schemas import ElementRecord, PageMeta, Sample


async def _get_cdp_session(browser_session: BrowserSession):
    return await browser_session.get_or_create_cdp_session()


async def _dump_outer_html(browser_session: BrowserSession, out: Path) -> None:
    cdp = await _get_cdp_session(browser_session)
    # 先拿到 document 的 root
    doc = await cdp.cdp_client.send.DOM.getDocument(
        params={"depth": -1, "pierce": True}, session_id=cdp.session_id
    )
    root_id = doc["root"]["nodeId"]
    html_resp = await cdp.cdp_client.send.DOM.getOuterHTML(
        params={"nodeId": root_id}, session_id=cdp.session_id
    )
    out.write_text(html_resp.get("outerHTML", ""), encoding="utf-8")


async def _dump_ax_tree(browser_session: BrowserSession, out: Path) -> None:
    cdp = await _get_cdp_session(browser_session)
    try:
        ax = await cdp.cdp_client.send.Accessibility.getFullAXTree(
            params={}, session_id=cdp.session_id
        )
    except Exception as e:
        ax = {"error": str(e)}
    out.write_text(json.dumps(ax, ensure_ascii=False, indent=2), encoding="utf-8")


async def _dump_screenshot(browser_session: BrowserSession, out: Path) -> None:
    data = await browser_session.take_screenshot(path=str(out))
    if data and not out.exists():
        # fallback
        out.write_bytes(data)


def _extract_raw_attrs_from_outer_html(
    outer_html: str, xpath: str | None
) -> tuple[dict[str, str], str | None]:
    """根据 browser-use 给的类 xpath 从原始 HTML 里粗略抠出一段，再用正则提属性。

    browser-use 的 xpath 形如 'html/body/div/div[2]/.../input'，不是标准 xpath；
    这里用"最后一段 tag"+附近上下文做粗匹配。拿不到就退化为 {} 和 None。

    E00 阶段只要能捕获 80% 样本就够用——不是要做通用 xpath 解析器。
    """
    if not xpath or not outer_html:
        return {}, None

    # 只要最后一段 tag（去掉索引）
    last = xpath.rstrip("/").rsplit("/", 1)[-1]
    tag = re.sub(r"\[\d+\]$", "", last).strip()
    if not tag:
        return {}, None

    # 在原始 HTML 里找第一个 <tag ...> 片段（简化实现，适合 E00 指标）
    # 对 input/img 找所有匹配然后让 locator 自行挑，这里只取"一段样本"
    pattern = re.compile(rf"<{re.escape(tag)}\b[^>]*?>", flags=re.IGNORECASE)
    m = pattern.search(outer_html)
    if not m:
        return {}, None

    snippet = m.group(0)
    # 解析属性
    attrs: dict[str, str] = {}
    attr_pat = re.compile(
        r'([a-zA-Z_:][\w:\-.]*)\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)'
    )
    for am in attr_pat.finditer(snippet):
        k = am.group(1)
        v = am.group(2).strip('"').strip("'")
        attrs[k] = v
    return attrs, snippet[:500]


def _node_to_element_record(
    idx: int, node: Any, outer_html: str
) -> ElementRecord:
    serialized_attrs = getattr(node, "attributes", None) or {}
    ax = getattr(node, "ax_node", None)
    ax_name = getattr(ax, "name", None) if ax else None
    ax_role = getattr(ax, "role", None) if ax else None

    xpath = getattr(node, "xpath", None)
    raw_attrs, raw_snippet = _extract_raw_attrs_from_outer_html(outer_html, xpath)

    snapshot = getattr(node, "snapshot_node", None)
    bbox = None
    if snapshot and getattr(snapshot, "bounds", None):
        b = snapshot.bounds
        bbox = {
            "x": getattr(b, "x", 0.0),
            "y": getattr(b, "y", 0.0),
            "width": getattr(b, "width", 0.0),
            "height": getattr(b, "height", 0.0),
        }

    return ElementRecord(
        index=idx,
        tag=getattr(node, "node_name", "") or "",
        xpath=xpath,
        stable_hash=getattr(node, "stable_hash", None),
        element_hash=getattr(node, "element_hash", None),
        serialized_attrs=serialized_attrs,
        ax_name=ax_name,
        ax_role=ax_role,
        raw_attrs=raw_attrs,
        raw_outer_html_snippet=raw_snippet,
        bbox=bbox,
    )


async def capture(
    browser_session: BrowserSession,
    page_name: str,
    run: int,
    out_dir: Path,
) -> Sample:
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    # 1) 简化 DOM（browser-use 给 LLM 看到的）
    state: BrowserStateSummary = await browser_session.get_browser_state_summary(
        include_screenshot=False, cached=False
    )
    llm_dom = state.dom_state.llm_representation()
    (out_dir / "llm_dom.txt").write_text(llm_dom, encoding="utf-8")

    # 2) 原始 HTML（给 capture 自用 + info_loss 分析）
    outer_html_path = out_dir / "outer_html.html"
    await _dump_outer_html(browser_session, outer_html_path)
    outer_html = outer_html_path.read_text(encoding="utf-8", errors="ignore")

    # 3) AX tree
    ax_path = out_dir / "ax_tree.json"
    await _dump_ax_tree(browser_session, ax_path)

    # 4) 截图
    screenshot_path = out_dir / "screenshot.png"
    await _dump_screenshot(browser_session, screenshot_path)

    # 5) 元素级记录
    selector_map = state.dom_state.selector_map or {}
    elements: list[ElementRecord] = []
    for idx, node in selector_map.items():
        try:
            elements.append(_node_to_element_record(idx, node, outer_html))
        except Exception as e:
            elements.append(
                ElementRecord(index=idx, tag="?", serialized_attrs={"_error": str(e)})
            )

    (out_dir / "selector_map.json").write_text(
        json.dumps(
            [e.model_dump(mode="json") for e in elements],
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )

    # 6) meta
    tabs = getattr(state, "tabs", []) or []
    viewport = {"width": 0, "height": 0}
    try:
        from PIL import Image  # noqa

        with Image.open(screenshot_path) as im:
            viewport = {"width": im.width, "height": im.height}
    except Exception:
        pass

    # 从 CDP 直接查真实 DPR 和 CSS 视口尺寸（消除启发式猜测）
    dpr = 1.0
    css_viewport = {"width": 0, "height": 0}
    try:
        cdp = await _get_cdp_session(browser_session)
        r = await cdp.cdp_client.send.Runtime.evaluate(
            params={
                "expression": (
                    "JSON.stringify({"
                    "dpr: window.devicePixelRatio,"
                    "cw: window.innerWidth,"
                    "ch: window.innerHeight"
                    "})"
                ),
                "returnByValue": True,
            },
            session_id=cdp.session_id,
        )
        val = r.get("result", {}).get("value")
        if val:
            d = json.loads(val)
            dpr = float(d.get("dpr", 1.0))
            css_viewport = {"width": int(d.get("cw", 0)), "height": int(d.get("ch", 0))}
    except Exception as ex:
        print(f"[warn] 查 DPR 失败，回退 1.0: {ex}")

    meta = PageMeta(
        name=page_name,
        run=run,
        url=getattr(state, "url", "") or "",
        title=getattr(state, "title", "") or "",
        viewport=viewport,
        css_viewport=css_viewport,
        device_pixel_ratio=dpr,
        capture_duration_ms=round((time.time() - t0) * 1000, 2),
        screenshot_path=str(screenshot_path),
        outer_html_path=str(outer_html_path),
        ax_tree_path=str(ax_path),
        llm_dom_path=str(out_dir / "llm_dom.txt"),
        selector_map_path=str(out_dir / "selector_map.json"),
    )
    (out_dir / "meta.json").write_text(
        meta.model_dump_json(indent=2), encoding="utf-8"
    )

    # 7) SoM 标注图（直接在采样目录下产出 screenshot_som.png）
    try:
        from .visualize_som import draw_som

        draw_som(out_dir)
    except Exception as ex:
        print(f"[warn] SoM 标注失败: {ex}")

    return Sample(meta=meta, elements=elements, llm_dom=llm_dom)