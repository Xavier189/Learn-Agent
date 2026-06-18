"""
designAgent.tools.captcha · 验证码识别接口（固化脚本用，VLM 实现）
==================================================================

设计原则：
  - 单一职责：图片路径进 → 答案字符串出
  - 不依赖 Playwright / browser-use / asyncio
  - 失败时抛 RuntimeError，让回放沙箱（replayer）能正常捕获 traceback
  - 后端用 VLM（视觉大模型）通过 OpenAI 兼容协议直接看图识别验证码，
    取代 ddddocr —— 这样验证码图片可以是「整页截图」，
    不需要先精确定位到 <img> 元素再截

固化脚本里典型用法：

    # 直接截整页，让 VLM 自己找出验证码
    await page.screenshot(path="captcha.png", full_page=False)
    code = solve_captcha("captcha.png")
    await page.locator("#code").fill(code)
"""

from __future__ import annotations

import base64
import os
from pathlib import Path

# 缺省 prompt：让 VLM 只输出「答案本身」，不解释
_DEFAULT_PROMPT = (
    "图片中包含一个验证码。请仅返回验证码的最终答案，不要任何解释、不要标点、"
    "不要前后缀。规则：\n"
    "1) 字符验证码（字母/数字混合）：原样输出（保留大小写）。\n"
    "2) 算式验证码（如 '9+4=?' 或 '2 × 3='）：返回计算结果（如 '13' 或 '6'）。\n"
    "3) 中文/英文文字描述题：返回最简短的答案。\n"
    "如果图片里有多处文字，仅识别看起来像验证码的那一处。"
)


def _resolve_llm_config() -> tuple[str, str, str]:
    """从环境变量读 LLM 配置（与 llm_factory.get_chat_model 对齐）。

    优先读 CAPTCHA_VLM_* 专用变量（验证码识别专用 VLM），
    退回到 DASHSCOPE_* 通用变量。

    返回 (api_key, base_url, model)。
    """
    # 优先：专用验证码 VLM
    api_key = os.getenv("CAPTCHA_VLM_API_KEY")
    base_url = os.getenv("CAPTCHA_VLM_BASE_URL")
    model = os.getenv("CAPTCHA_VLM_MODEL")
    if api_key and base_url and model:
        return api_key, base_url, model

    # 退回到通用 DASHSCOPE 配置
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise RuntimeError(
            "captcha VLM 需要 CAPTCHA_VLM_API_KEY 或 DASHSCOPE_API_KEY，"
            "请检查项目根 .env 是否被加载"
        )
    base_url = os.getenv(
        "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    model = (
        os.getenv("CAPTCHA_VLM_MODEL")
        or os.getenv("DASHSCOPE_MODEL")
        or "doubao-seed-2.0-pro"
    )
    return api_key, base_url, model


def _image_to_data_url(image_path: Path) -> str:
    """把图片转成 OpenAI vision 接口要的 data URL。"""
    suffix = image_path.suffix.lower().lstrip(".")
    mime = {
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "webp": "image/webp",
        "gif": "image/gif",
        "bmp": "image/bmp",
    }.get(suffix, "image/png")
    raw = image_path.read_bytes()
    if not raw:
        raise RuntimeError(f"captcha 图片为空: {image_path}")
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


def solve_captcha(image_path: str | Path, *, prompt: str | None = None) -> str:
    """识别验证码图片（VLM 后端）。

    Parameters
    ----------
    image_path : str | Path
        本地图片文件路径（PNG / JPG / WebP）。建议是 Playwright
        `page.screenshot(path=...)` 落盘的整页截图——VLM 自己会从图里找出验证码。
    prompt : str | None
        覆盖默认的识别 prompt（一般不用改）。

    Returns
    -------
    str : 验证码答案
        - 字符验证码：原文本（大小写保留）
        - 算式验证码：算式结果（如 "9+4=?" → "13"）

    Raises
    ------
    FileNotFoundError : 图片不存在
    RuntimeError      : VLM 调用失败 / 返回空
    """
    p = Path(image_path)
    if not p.exists():
        raise FileNotFoundError(f"captcha image not found: {p}")

    api_key, base_url, model = _resolve_llm_config()
    data_url = _image_to_data_url(p)

    try:
        from openai import OpenAI  # noqa: PLC0415
    except ImportError as e:
        raise RuntimeError(
            "captcha VLM 后端依赖 openai，请 `pip install openai`"
            f"（原始错误：{e}）"
        ) from e

    client = OpenAI(api_key=api_key, base_url=base_url)

    user_prompt = prompt or _DEFAULT_PROMPT
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
            temperature=0.0,
            max_tokens=4096,
        )
    except Exception as e:
        print(
            f"[captcha] VLM raised: {type(e).__name__}: {e} "
            f"(img={p.name}, {p.stat().st_size}B, model={model})"
        )
        raise RuntimeError(
            f"captcha VLM call failed: {type(e).__name__}: {e}"
        ) from e

    raw = ""
    try:
        raw = (resp.choices[0].message.content or "").strip()
    except Exception:
        raw = ""

    # 模型可能输出 "答案：13" / "结果是 ABCD" 之类，做一次轻量清洗：
    # 去常见前缀和首尾标点，但不改变字母数字主体
    cleaned = _clean_vlm_answer(raw)

    if not cleaned:
        print(
            f"[captcha] VLM returned empty (img={p.name}, "
            f"{p.stat().st_size}B, model={model}, raw={raw!r})"
        )
        raise RuntimeError(
            f"captcha unrecognized (image={p.name}, model={model}, raw={raw!r})"
        )

    print(
        f"[captcha] VLM ok → {cleaned!r}  "
        f"(img={p.name}, {p.stat().st_size}B, model={model}, raw={raw!r})"
    )
    return cleaned


def _clean_vlm_answer(text: str) -> str:
    """去掉常见的解释性前缀，留下纯答案。

    例：'答案：ABCD' → 'ABCD'
        '验证码是 13'  → '13'
        '"6"'         → '6'
        '`HJ47`'      → 'HJ47'
    """
    if not text:
        return ""
    s = text.strip()
    # 去掉成对引号 / 反引号 / 括号
    pairs = ['""', "''", "``", "「」", "『』", "[]", "()", "（）"]
    changed = True
    while changed and len(s) >= 2:
        changed = False
        for pair in pairs:
            if s[0] == pair[0] and s[-1] == pair[1]:
                s = s[1:-1].strip()
                changed = True
                break

    # 去常见中文前缀
    prefixes = [
        "答案是", "答案：", "答案:", "答案",
        "结果是", "结果：", "结果:", "结果",
        "验证码是", "验证码：", "验证码:", "验证码",
        "the answer is", "answer:", "answer is",
    ]
    lower = s.lower()
    for pref in prefixes:
        if lower.startswith(pref):
            s = s[len(pref):].strip(" :：.。").strip()
            lower = s.lower()
    # 如果模型回了多行，取最后一行（一般是结论）
    if "\n" in s:
        last = s.splitlines()[-1].strip()
        if last:
            s = last
    return s


__all__ = ["solve_captcha"]