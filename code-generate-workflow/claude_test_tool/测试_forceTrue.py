import asyncio, sys
sys.path.insert(0, 'src')
from dotenv import load_dotenv; load_dotenv()

async def test():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        page = await browser.new_page()
        await page.goto('https://clourge.jd.com/#/login', wait_until='domcontentloaded')
        await asyncio.sleep(2)

        username_input = page.get_by_placeholder('账号/手机号')
        password_input = page.get_by_placeholder('密码')
        captcha_input = page.get_by_placeholder('验证码')
        agree_checkbox = page.locator('xpath=/html/body/div/div/div[3]/form/div[4]/div/label')
        login_btn = page.get_by_role('button', name='登录', exact=True)

        await username_input.click(force=True)
        await asyncio.sleep(0.5)
        await username_input.fill('zwtest7')
        await asyncio.sleep(0.5)

        await password_input.click(force=True)
        await asyncio.sleep(0.5)
        await password_input.fill('Cuishou1!')
        await asyncio.sleep(0.5)

        await captcha_input.click(force=True)
        await asyncio.sleep(0.5)
        await captcha_input.fill('test1')
        await asyncio.sleep(0.5)

        await agree_checkbox.click(force=True)
        await asyncio.sleep(0.5)

        await login_btn.click(force=True)
        await asyncio.sleep(5)

        print(f'URL: {page.url}')
        await browser.close()

asyncio.run(test())
