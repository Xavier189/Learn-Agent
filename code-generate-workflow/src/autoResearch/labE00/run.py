"""
E00 · 实验编排入口
====================

目的：不跑 Agent loop，只做"静态采样 + 静态分析"。
  流程：
    1. 启动 BrowserSession（headless=False，支持 --cdp-url 外挂浏览器）
    2. 依次到达三个页面状态：
         login              —— 刚打开登录页
         login_filled       —— JS 填好 用户名/密码
         captcha_refreshed  —— 点一次验证码图片（src=/login/verifyCode...）
       每个状态连续抓 2 次，中间 sleep 1.5s
    3. 分析：coverage / stability / info_loss / semantic_hit
    4. 落盘 report.json + report.md

运行：
    cd src/autoResearch
    python -m labE00.run                  # 默认跑全部
    python -m labE00.run --only login     # 只跑 login 页
    python -m labE00.run --cdp-url http://127.0.0.1:9222   # 连外部 Chrome（反爬降级 A）
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

# ---------- 路径 / 依赖 ----------

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent  # myAgent/
sys.path.insert(0, str(PROJECT_ROOT / "browser-use"))
sys.path.insert(0, str(PROJECT_ROOT / "src" / "autoResearch"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env")

from browser_use import BrowserSession  # noqa: E402

from labE00.analyze import (  # noqa: E402
    analyze_coverage_and_hit,
    analyze_info_loss,
    analyze_stability,
    evaluate_pass,
)
from labE00.capture import capture  # noqa: E402
from labE00.schemas import E00Report, Sample  # noqa: E402
from labE00.targets import targets_for  # noqa: E402


LOGIN_URL = "https://yxka-open.jd.com/signin"
USERNAME = "agentClaw"
PASSWORD = "Aa123456"

ALL_PAGES = ("login", "login_filled", "captcha_refreshed")


# ---------- 页面状态操作 ----------


async def _goto_login(session: BrowserSession) -> None:
    cdp = await session.get_or_create_cdp_session()
    await cdp.cdp_client.send.Page.navigate(
        params={"url": LOGIN_URL}, session_id=cdp.session_id
    )
    await asyncio.sleep(3)  # 等 SPA 首屏


async def _fill_login_form(session: BrowserSession) -> None:
    """用 JS 填表单——不点登录按钮。"""
    cdp = await session.get_or_create_cdp_session()
    js = f"""
    (function(){{
        function setValue(selectors, val) {{
            for (const s of selectors) {{
                const el = document.querySelector(s);
                if (el) {{
                    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    setter.call(el, val);
                    el.dispatchEvent(new Event('input',  {{bubbles:true}}));
                    el.dispatchEvent(new Event('change', {{bubbles:true}}));
                    return true;
                }}
            }}
            return false;
        }}
        const u = setValue(['#username', 'input[name=account]', 'input[placeholder*="用户名"]'], {USERNAME!r});
        const p = setValue(['#password', 'input[type=password]', 'input[placeholder*="密码"]'], {PASSWORD!r});
        return {{u, p}};
    }})();
    """
    try:
        await cdp.cdp_client.send.Runtime.evaluate(
            params={"expression": js, "returnByValue": True},
            session_id=cdp.session_id,
        )
    except Exception as e:
        print(f"[warn] fill form failed: {e}")
    await asyncio.sleep(1.0)


async def _refresh_captcha(session: BrowserSession) -> None:
    """点击验证码图片触发刷新。"""
    cdp = await session.get_or_create_cdp_session()
    js = """
    (function(){
        const imgs = document.querySelectorAll('img');
        for (const img of imgs) {
            const src = img.getAttribute('src') || '';
            if (src.includes('verifyCode') || src.includes('captcha') || src.includes('code')) {
                img.click();
                return src;
            }
        }
        return null;
    })();
    """
    try:
        await cdp.cdp_client.send.Runtime.evaluate(
            params={"expression": js, "returnByValue": True},
            session_id=cdp.session_id,
        )
    except Exception as e:
        print(f"[warn] refresh captcha failed: {e}")
    await asyncio.sleep(1.5)


# ---------- 编排 ----------


async def run_experiment(
    out_root: Path,
    only: list[str] | None = None,
    cdp_url: str | None = None,
) -> E00Report:
    pages_to_run = only or list(ALL_PAGES)
    run_id = out_root.name

    kwargs = {"headless": False}
    if cdp_url:
        kwargs = {"cdp_url": cdp_url}
    session = BrowserSession(**kwargs)
    await session.start()

    samples: dict[tuple[str, int], Sample] = {}

    try:
        for page in pages_to_run:
            print(f"\n=== page: {page} ===")
            if page == "login":
                await _goto_login(session)
            elif page == "login_filled":
                if ("login", 1) not in samples:
                    await _goto_login(session)
                await _fill_login_form(session)
            elif page == "captcha_refreshed":
                # 前置：已经在登录页
                await _refresh_captcha(session)

            for r in (1, 2):
                out_dir = out_root / page / f"run{r}"
                print(f"  -> capturing run{r} -> {out_dir}")
                s = await capture(session, page, r, out_dir)
                samples[(page, r)] = s
                print(f"     elements={len(s.elements)}  dur={s.meta.capture_duration_ms:.0f}ms")
                if r == 1:
                    await asyncio.sleep(1.5)
    finally:
        try:
            await session.stop()
        except Exception:
            pass

    # ---------- 分析 ----------
    coverages, hits, losses, stabilities = [], [], [], []

    for (page, r), s in samples.items():
        tgts = targets_for(page)
        cov, hit = analyze_coverage_and_hit(s, tgts)
        coverages.append(cov)
        hits.append(hit)
        losses.append(analyze_info_loss(s))

    for page in pages_to_run:
        if (page, 1) in samples and (page, 2) in samples:
            stabilities.append(
                analyze_stability(samples[(page, 1)], samples[(page, 2)])
            )

    passed, failed = evaluate_pass(
        coverages, stabilities, hits,
        core_three_required_pages=[p for p in ("login", "login_filled") if p in pages_to_run],
    )

    report = E00Report(
        run_id=run_id,
        coverages=coverages,
        stabilities=stabilities,
        info_losses=losses,
        semantic_hits=hits,
        passed=passed,
        failed_criteria=failed,
    )
    (out_root / "report.json").write_text(
        report.model_dump_json(indent=2), encoding="utf-8"
    )
    (out_root / "report.md").write_text(_render_markdown(report), encoding="utf-8")
    return report


# ---------- Markdown 渲染 ----------


def _render_markdown(r: E00Report) -> str:
    lines = [f"# E00 Report — {r.run_id}", ""]
    lines.append(f"**总判定：** {'✅ PASS' if r.passed else '❌ FAIL'}")
    if r.failed_criteria:
        lines.append("\n**未过项：**")
        for f in r.failed_criteria:
            lines.append(f"- {f}")

    lines += ["", "## 1. Coverage (关键控件命中率)", ""]
    lines.append("| page | run | total | hit | rate | missed |")
    lines.append("|---|---|---|---|---|---|")
    for c in r.coverages:
        miss = ",".join(c.missed_labels) or "-"
        lines.append(
            f"| {c.page_name} | {c.run} | {c.total_targets} | {c.hit_count} | {c.hit_rate:.2%} | {miss} |"
        )

    lines += ["", "## 2. Semantic Hit Layer (命中分层)", ""]
    lines.append("| page | run | serialized | ax | **raw** | miss |")
    lines.append("|---|---|---|---|---|---|")
    for h in r.semantic_hits:
        lines.append(
            f"| {h.page_name} | {h.run} | {h.serialized} | {h.ax} | **{h.raw}** | {h.miss} |"
        )
    lines.append("\n> `raw` 列 > 0 = 简化 DOM 已丢失关键属性，必须回原始 HTML 才找到。")

    lines += ["", "## 3. Stability (同页两次抓取)", ""]
    lines.append("| page | xpath_overlap | stable_hash_cons | index_cons | elems |")
    lines.append("|---|---|---|---|---|")
    for s in r.stabilities:
        lines.append(
            f"| {s.page_name} | {s.xpath_overlap:.2%} | {s.stable_hash_consistency:.2%} | "
            f"{s.index_consistency:.2%} | {s.elements_a}/{s.elements_b} |"
        )

    lines += ["", "## 4. Info Loss (简化 attrs vs 原始 attrs)", ""]
    lines.append("| page | run | total | with_loss | loss_ratio | critical_lost |")
    lines.append("|---|---|---|---|---|---|")
    for l in r.info_losses:
        cl = ", ".join(f"{k}={v}" for k, v in l.critical_lost.items() if v)
        lines.append(
            f"| {l.page_name} | {l.run} | {l.elements_total} | {l.elements_with_loss} | "
            f"{l.loss_ratio:.2%} | {cl or '-'} |"
        )

    lines += ["", "### Top 丢失的属性名", ""]
    for l in r.info_losses:
        tops = ", ".join(f"`{k}`×{n}" for k, n in l.top_lost_attrs[:8])
        lines.append(f"- **{l.page_name}/run{l.run}**: {tops or '无丢失'}")

    return "\n".join(lines) + "\n"


# ---------- CLI ----------


def _cli() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", choices=ALL_PAGES, help="只跑指定页面")
    ap.add_argument("--cdp-url", default=None, help="连外部 Chrome 的 CDP URL，反爬降级 A")
    ap.add_argument("--out-root", default=None, help="产物根目录，默认 artifacts_E00/<ts>")
    args = ap.parse_args()

    if args.out_root:
        out = Path(args.out_root)
    else:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = PROJECT_ROOT / "src" / "autoResearch" / "labE00" / "artifacts" / ts
    out.mkdir(parents=True, exist_ok=True)
    print(f"产物根目录: {out}")

    report = asyncio.run(run_experiment(out, only=args.only, cdp_url=args.cdp_url))
    print("\n" + "=" * 60)
    print(f"判定: {'✅ PASS' if report.passed else '❌ FAIL'}")
    if report.failed_criteria:
        print("未过项：")
        for f in report.failed_criteria:
            print(f"  - {f}")
    print(f"报告: {out / 'report.md'}")


if __name__ == "__main__":
    _cli()