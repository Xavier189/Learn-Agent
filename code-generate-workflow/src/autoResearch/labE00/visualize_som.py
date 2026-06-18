"""
E00 · Set-of-Mark 可视化
==========================

不跑 browser，直接读 E00 采样产物：
  输入:   screenshot.png + selector_map.json
  输出:   screenshot_som.png  （带编号框的 SoM 图）

绘制策略：
  - 元素用彩色虚线矩形框（不覆盖内容）
  - 编号标签放在**元素外部**，通过引导线连回元素角
  - 候选位置：上/下/左/右，自动避让已有标签
  - 标签=彩色底 + 白色数字

用法:
  python -m labE00.visualize_som <run_dir>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "browser-use"))

from browser_use.browser.python_highlights import (  # noqa: E402
    get_cross_platform_font,
    get_element_color,
)


# ---------- helpers ----------


def _estimate_dpr(bbs: list[dict], img_w: int) -> float:
    max_css_x = max(b["x"] + b["width"] for b in bbs)
    candidates = [1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0]
    best_dpr, best_diff = 1.0, float("inf")
    for d in candidates:
        scaled = max_css_x * d
        if scaled > img_w + 2:
            continue
        diff = img_w - scaled
        if diff < best_diff:
            best_diff, best_dpr = diff, d
    return best_dpr


def _draw_dashed_rect(draw, box, color, width=2, dash=6, gap=6):
    x1, y1, x2, y2 = box

    def hline(a, b, c):
        x = a
        while x < c:
            xe = min(x + dash, c)
            draw.line([(x, b), (xe, b)], fill=color, width=width)
            x += dash + gap

    def vline(a, b, d):
        y = b
        while y < d:
            ye = min(y + dash, d)
            draw.line([(a, y), (a, ye)], fill=color, width=width)
            y += dash + gap

    hline(x1, y1, x2)
    hline(x1, y2, x2)
    vline(x1, y1, y2)
    vline(x2, y1, y2)


def _text_size(draw, text, font):
    l, t, r, b = draw.textbbox((0, 0), text, font=font)
    return r - l, b - t


def _overlap(a, b):
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def _pick_label_pos(elem_box, lw, lh, img_w, img_h, occupied):
    x1, y1, x2, y2 = elem_box
    pad = 4
    candidates = [
        (x1,           y1 - lh - pad),          # 上左
        (x2 - lw,      y1 - lh - pad),          # 上右
        (x1,           y2 + pad),               # 下左
        (x2 - lw,      y2 + pad),               # 下右
        (x1 - lw - pad, y1),                    # 左
        (x2 + pad,     y1),                     # 右
    ]
    for lx, ly in candidates:
        if lx < 0 or ly < 0 or lx + lw > img_w or ly + lh > img_h:
            continue
        rect = (lx, ly, lx + lw, ly + lh)
        if not any(_overlap(rect, o) for o in occupied):
            return rect
    # 兜底：贴元素左上角外部，允许轻微越界
    return (max(0, x1 - lw), max(0, y1 - lh), x1, y1)


# ---------- main ----------


def draw_som(run_dir: Path) -> Path:
    shot = run_dir / "screenshot.png"
    sm_json = run_dir / "selector_map.json"
    assert shot.exists() and sm_json.exists(), f"缺文件: {shot} / {sm_json}"

    image = Image.open(shot).convert("RGBA")
    draw = ImageDraw.Draw(image)
    img_w, img_h = image.size

    label_font_size = max(14, min(28, int(img_w * 0.012)))
    font = get_cross_platform_font(label_font_size) or ImageFont.load_default()

    elements = json.loads(sm_json.read_text(encoding="utf-8"))
    bbs = [e["bbox"] for e in elements if e.get("bbox")]
    if not bbs:
        print("⚠️  selector_map 中无 bbox 数据")
        image.close()
        return shot

    # DPR 优先从 meta.json 读真实值；其次用 css_viewport 推算；最后才启发式
    meta_path = run_dir / "meta.json"
    dpr = None
    css_w = css_h = None
    if meta_path.exists():
        try:
            m = json.loads(meta_path.read_text(encoding="utf-8"))
            d = float(m.get("device_pixel_ratio") or 0)
            if d > 0:
                dpr = d
            cv = m.get("css_viewport") or {}
            css_w = cv.get("width") or None
            css_h = cv.get("height") or None
        except Exception:
            pass

    if dpr:
        dpr_src = "meta.device_pixel_ratio"
    elif css_w and img_w:
        dpr = round(img_w / css_w, 4)
        dpr_src = "css_viewport/img"
    else:
        dpr = _estimate_dpr(bbs, img_w)
        dpr_src = "启发式"

    print(
        f"[viz] image={img_w}x{img_h}  css={css_w}x{css_h}  "
        f"DPR={dpr} ({dpr_src})  font={label_font_size}px"
    )

    occupied: list[tuple[int, int, int, int]] = []
    drawn = 0

    for e in elements:
        bb = e.get("bbox")
        if not bb:
            continue
        x1 = max(0, min(int(bb["x"] * dpr), img_w - 1))
        y1 = max(0, min(int(bb["y"] * dpr), img_h - 1))
        x2 = max(0, min(int((bb["x"] + bb["width"]) * dpr), img_w - 1))
        y2 = max(0, min(int((bb["y"] + bb["height"]) * dpr), img_h - 1))
        if x2 <= x1 + 2 or y2 <= y1 + 2:
            continue

        tag = (e.get("tag") or "").lower()
        color = get_element_color(tag)
        text = str(e["index"])

        # 虚线框
        _draw_dashed_rect(draw, (x1, y1, x2, y2), color, width=2)

        # 外置标签
        tw, th = _text_size(draw, text, font)
        pad_x, pad_y = 6, 3
        lw, lh = tw + pad_x * 2, th + pad_y * 2
        rect = _pick_label_pos((x1, y1, x2, y2), lw, lh, img_w, img_h, occupied)
        lx1, ly1, lx2, ly2 = rect

        draw.rectangle([lx1, ly1, lx2, ly2], fill=color, outline="white", width=1)
        draw.text((lx1 + pad_x, ly1 + pad_y - 2), text, fill="white", font=font)

        # 引导线（标签中心 → 元素最近角）
        mid = ((lx1 + lx2) // 2, (ly1 + ly2) // 2)
        corners = [(x1, y1), (x2, y1), (x1, y2), (x2, y2)]
        tgt = min(corners, key=lambda c: (c[0] - mid[0]) ** 2 + (c[1] - mid[1]) ** 2)
        draw.line([mid, tgt], fill=color, width=1)

        occupied.append(rect)
        drawn += 1

    print(f"[viz] 画了 {drawn}/{len(elements)} 个元素")
    out = run_dir / "screenshot_som.png"
    image.save(out)
    image.close()
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python -m labE00.visualize_som <run_dir>")
        sys.exit(1)
    out = draw_som(Path(sys.argv[1]))
    print(f"✅ SoM 图已生成: {out}")