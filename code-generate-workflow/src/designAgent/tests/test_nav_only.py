"""
诊断版本：手动跑 T01 固化脚本，看到底每轮循环卡在哪里。
"""
import asyncio
import importlib
import importlib.util
import os
import sys
import traceback
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

load_dotenv(PROJECT_ROOT / ".env")

# ── 配置区 ──────────────────────────────────────────
START_URL = "https://yxka-open.jd.com/signin"
# 跑刚才失败的 attempt 2（用了 #code ~ img 这个 locator）
SCRIPT = PROJECT_ROOT / "src/designAgent/artifacts/20260428_154830_jd_login_yxka/codegen_sandbox/T01/step_iter_2.py"
# ────────────────────────────────────────────────────


async def main():
    from playwright.async_api import async_playwright

    env = {
        "username": os.environ["JD_YXKA_USERNAME"],
        "password": os.environ["JD_YXKA_PASSWORD"],
    }

    spec = importlib.util.spec_from_file_location("step_module", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    print(f"[script] {SCRIPT.name}")
    print(f"[script] code preview:")
    print(SCRIPT.read_text(encoding="utf-8"))
    print("---" * 20)

    async with async_playwright() as pw:
        # 用沙箱同款的 launch 参数：headless=False
        browser = await pw.chromium.launch(headless=False)
        # 用沙箱同款 viewport
        context = await browser.new_context(viewport={"width": 1280, "height": 800})
        page = await context.new_page()

        # 监听 captcha_img locator 是否真的能找到
        await page.goto(START_URL, wait_until="domcontentloaded")
        print(f"[nav] → {page.url}")

        # 先验证一下 captcha 候选 locator 是否能定位到
        await asyncio.sleep(2)
        for sel in ["#code ~ img", "img.code-img", "form img", "#captchaImg", "div:has(#code) img"]:
            try:
                cnt = await page.locator(sel).count()
                print(f"[probe] {sel!r:30s}  count={cnt}")
            except Exception as e:
                print(f"[probe] {sel!r:30s}  err={e}")

        try:
            await asyncio.wait_for(mod.run(page, env), timeout=240.0)
            print(f"[done] url={page.url}")
            await asyncio.sleep(15)
        except Exception as e:
            print(f"[error] {type(e).__name__}: {e}")
            traceback.print_exc()
            await asyncio.sleep(30)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())