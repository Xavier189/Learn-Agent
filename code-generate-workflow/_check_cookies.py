"""检查 clourge.jd.com 的登录态存储位置。
运行方式：先手动登录 clourge.jd.com，然后运行此脚本。
"""
import asyncio
import json
from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        # 连接到已有的浏览器（需要先启动带 remote debugging 的浏览器）
        # 或者直接启动新浏览器，手动登录后检查
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()

        print("请在浏览器中手动登录 clourge.jd.com，登录成功后按回车继续...")
        await page.goto("https://clourge.jd.com/#/login")
        input("登录成功后按回车...")

        # 1. 检查所有 cookie（包括 HttpOnly）
        cookies = await context.cookies("https://clourge.jd.com")
        print(f"\n=== Cookies ({len(cookies)} 个) ===")
        for c in cookies:
            print(f"  {c['name']}={c['value'][:30]}... "
                  f"domain={c.get('domain')} httpOnly={c.get('httpOnly')} "
                  f"secure={c.get('secure')} sameSite={c.get('sameSite')}")

        # 2. 检查 localStorage
        ls = await page.evaluate("() => Object.entries(localStorage)")
        print(f"\n=== localStorage ({len(ls)} 个) ===")
        for k, v in ls:
            print(f"  {k}={v[:60]}...")

        # 3. 检查 sessionStorage
        ss = await page.evaluate("() => Object.entries(sessionStorage)")
        print(f"\n=== sessionStorage ({len(ss)} 个) ===")
        for k, v in ss:
            print(f"  {k}={v[:60]}...")

        # 4. 检查 storage_state 捕获的内容
        storage = await context.storage_state()
        print(f"\n=== storage_state 捕获 ===")
        print(f"  cookies: {len(storage.get('cookies', []))}")
        print(f"  origins: {len(storage.get('origins', []))}")

        # 5. 导出 storage_state 文件
        with open("_check_storage.json", "w", encoding="utf-8") as f:
            json.dump(storage, f, ensure_ascii=False, indent=2)
        print(f"\nstorage_state 已导出到 _check_storage.json")

        await browser.close()


asyncio.run(main())
