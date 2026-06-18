#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
JD outbound login bootstrap.

职责：
1. 打开登录页
2. 自动填写账号密码
3. 使用 ddddocr 识别验证码并重试
4. 登录成功后保存 Playwright storage state

默认应由实例 wrapper 传入或绑定实例私有路径：
- `auth/login_credentials.json`
- `artifacts/auth/<instance>_state.json`

该文件可被 Node/Playwright runner 直接作为 storageState 复用。
"""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Optional

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright
except ModuleNotFoundError:
    raise SystemExit(
        "缺少依赖：playwright。\n"
        "请先执行：python3 -m pip install playwright\n"
        "并执行：python3 -m playwright install chromium"
    )

try:
    import ddddocr
except ModuleNotFoundError:
    raise SystemExit(
        "缺少依赖：ddddocr（用于验证码识别）。\n"
        "请先执行：python3 -m pip install ddddocr"
    )

LOGIN_URL = "https://yxka-open.jd.com/signin"
BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_ROOT = Path(os.environ["CALLCENTER_INSTANCE_ROOT"]).resolve() if os.getenv("CALLCENTER_INSTANCE_ROOT") else None
DEFAULT_AUTH_PATH = (
    INSTANCE_ROOT / "artifacts" / "auth" / "jd_outbound_call_state.json"
    if INSTANCE_ROOT
    else BASE_DIR / "artifacts" / "auth" / "jd_outbound_call_state.json"
)
DEFAULT_CREDENTIALS_PATH = (
    INSTANCE_ROOT / "auth" / "login_credentials.json"
    if INSTANCE_ROOT
    else BASE_DIR / "login_credentials.example.json"
)
DEFAULT_MAX_RETRIES = 15


def parse_args():
    parser = argparse.ArgumentParser(description="登录 JD 外呼系统并保存会话")
    parser.add_argument("--credentials", default=str(DEFAULT_CREDENTIALS_PATH))
    parser.add_argument("--auth-path", default=str(DEFAULT_AUTH_PATH))
    parser.add_argument("--max-retries", type=int, default=DEFAULT_MAX_RETRIES)
    return parser.parse_args()


def load_credentials(path_str: str):
    env_username = os.getenv("JD_CALLCENTER_USERNAME") or os.getenv("OUTBOUND_LOGIN_USERNAME")
    env_password = os.getenv("JD_CALLCENTER_PASSWORD") or os.getenv("OUTBOUND_LOGIN_PASSWORD")
    if env_username and env_password:
        return {"username": env_username, "password": env_password}

    path = Path(path_str)
    if not path.exists():
        raise SystemExit(f"找不到凭证文件：{path}")

    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    credentials = {
        "username": str(data.get("username", "")).strip(),
        "password": str(data.get("password", "")).strip(),
    }
    if (
        not credentials["username"]
        or not credentials["password"]
        or credentials["username"].startswith("your-")
        or credentials["password"].startswith("your-")
    ):
        raise SystemExit(f"凭证文件不可用，请改实例私有凭证文件：{path}")
    return credentials


def solve_captcha(image_bytes: bytes, ocr_engine) -> Optional[str]:
    raw_text = ocr_engine.classification(image_bytes)
    clean_text = (
        raw_text.replace(" ", "")
        .replace("=", "")
        .replace("?", "")
        .replace("？", "")
    )

    math_match = re.match(r"(\d+)([+\-*/xX])(\d+)", clean_text)
    if math_match:
        num1 = int(math_match.group(1))
        op = math_match.group(2).lower()
        num2 = int(math_match.group(3))
        if op == "+":
            return str(num1 + num2)
        if op == "-":
            return str(num1 - num2)
        if op in ["*", "x"]:
            return str(num1 * num2)

    char_match = re.match(r"^[a-zA-Z0-9]{5,6}$", clean_text)
    if char_match:
        return clean_text

    print(f" [分类器拦截] OCR原始结果: '{raw_text}' -> 清洗后: '{clean_text}'，不符合规范，丢弃。")
    return None


def is_logged_in(page) -> bool:
    if "signin" not in page.url.lower():
        return True
    try:
        login_btn = (
            page.locator("button, [role='button'], [class*='btn'], [class*='Button']")
            .filter(has_text=re.compile(r"登\s*录"))
            .locator("visible=true")
            .first
        )
        return not login_btn.is_visible()
    except PlaywrightError:
        return True


def execute_login_loop(page, credentials, max_retries: int):
    print("正在初始化本地 OCR 引擎...")
    ocr = ddddocr.DdddOcr(show_ad=False)

    username_input = page.locator("input[placeholder*='用户'], input[placeholder*='账号'], input[type='text']").first
    password_input = page.locator("input[placeholder*='密码'], input[type='password']").first
    captcha_input = page.locator("input[placeholder*='验证码']").first
    captcha_img = page.locator("img[src*='captcha'], img").last

    login_button_primary = page.get_by_role("button", name=re.compile(r"登\s*录")).locator("visible=true").first
    login_button_fallback = page.locator("[class*='btn']:visible, [class*='Button']:visible").filter(
        has_text=re.compile(r"登\s*录")
    ).first

    page.wait_for_load_state("domcontentloaded")
    username_input.wait_for(state="visible", timeout=10000)

    print("填写账号密码...")
    username_input.fill(credentials["username"])
    password_input.fill(credentials["password"])

    for attempt in range(1, max_retries + 1):
        print(f"\n--- 尝试登录 第 {attempt}/{max_retries} 次 ---")

        try:
            captcha_img.wait_for(state="visible", timeout=3000)
            img_bytes = captcha_img.screenshot()
        except PlaywrightError:
            print("未能定位到验证码图片，可能已登录成功或页面结构改变。")
            break

        result = solve_captcha(img_bytes, ocr)
        if not result:
            print("识别结果不可靠，点击图片刷新...")
            captcha_img.click()
            page.wait_for_timeout(1500)
            continue

        print(f"识别/计算得到最终结果: {result}")
        captcha_input.fill(result)
        captcha_input.press("Tab")
        print("触发失焦事件，等待页面状态同步...")
        page.wait_for_timeout(1500)

        print("执行点击动作...")
        try:
            login_button_primary.click(timeout=3000)
        except PlaywrightError:
            print("常规按钮未命中，启动兜底点击...")
            login_button_fallback.click(force=True, timeout=3000)

        page.wait_for_timeout(2000)
        if is_logged_in(page):
            print("=> 登录判定成功！")
            return

        print("=> 页面未跳转，准备刷新验证码重试...")
        try:
            captcha_input.fill("")
            captcha_img.click()
            page.wait_for_timeout(1000)
        except PlaywrightError:
            pass

    raise SystemExit("达到最大重试次数，登录失败。请检查账号密码状态或人工介入。")


def main():
    args = parse_args()
    credentials = load_credentials(args.credentials)
    auth_path = Path(args.auth_path)
    auth_path.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()

        print(f"正在访问 {LOGIN_URL} ...")
        page.goto(LOGIN_URL, wait_until="networkidle")
        execute_login_loop(page, credentials, args.max_retries)

        context.storage_state(path=str(auth_path))
        print(f"\n✅ 会话已成功保存至 {auth_path}")
        browser.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\n已手动取消。")
