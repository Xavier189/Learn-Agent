"""
test_captcha_vlm · 验证 VLM 验证码识别通路
=============================================

跑法（项目根）：
    python -m src.designAgent.tests.test_captcha_vlm

它做两件事：
  1. 如果命令行带了图片路径 → 直接对那张图调 VLM
  2. 否则用 Playwright 打开京东 yxka 登录页，截整页，再调 VLM
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env")

from src.designAgent.tools.captcha import solve_captcha  # noqa: E402


def test_with_image(path: Path) -> None:
    print(f"[test] 单图模式 → {path}")
    answer = solve_captcha(path)
    print(f"[test] 答案 = {answer!r}")


async def test_with_live_page() -> None:
    from playwright.async_api import async_playwright  # noqa: PLC0415

    out_dir = PROJECT_ROOT / "src" / "designAgent" / "artifacts" / "_captcha_probe"
    out_dir.mkdir(parents=True, exist_ok=True)
    shot_path = out_dir / "fullpage.png"

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=False)
        context = await browser.new_context(viewport={"width": 1280, "height": 800})
        page = await context.new_page()
        try:
            await page.goto(
                "https://yxka-open.jd.com/signin",
                wait_until="domcontentloaded",
                timeout=30000,
            )
            print(f"[test] navigated → {page.url}")
            # 等 captcha 出现
            await asyncio.sleep(2.0)

            # 跑 3 轮：每轮截整页 → VLM 识别 → 打印结果
            for i in range(1, 4):
                await page.screenshot(path=str(shot_path), full_page=False)
                print(f"\n[round {i}] 整页截图 → {shot_path} ({shot_path.stat().st_size}B)")
                try:
                    answer = solve_captcha(shot_path)
                    print(f"[round {i}] VLM → {answer!r}")
                except Exception as e:
                    print(f"[round {i}] VLM 失败: {type(e).__name__}: {e}")
                # 让验证码自然换一张：刷新页面比较暴力但可靠
                await page.reload(wait_until="domcontentloaded")
                await asyncio.sleep(1.5)
        finally:
            await asyncio.sleep(2)
            await browser.close()


def main() -> None:
    if len(sys.argv) > 1:
        p = Path(sys.argv[1])
        if not p.exists():
            print(f"[test] 找不到图片: {p}")
            sys.exit(1)
        test_with_image(p)
    else:
        asyncio.run(test_with_live_page())


if __name__ == "__main__":
    main()