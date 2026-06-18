"""
designAgent.tools.captcha_tool · 字符验证码识别（VLM 后端）
=====================================================

内部转调 captcha.solve_captcha（VLM 实现）。

提供两层 API：
  - solve_captcha_bytes(img_bytes) : 纯字节输入（适合从 CDP 截图直接喂）
  - solve_captcha_file(path)        : 文件输入（适合已经落盘的情况）

同时提供 register_captcha_action_for_browser_use(controller)——
把它注册成 browser-use Controller 的自定义 action，让 LLM 可以在 Agent loop
里直接调用 `solve_captcha(image_index=NN)` 动作。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from .captcha import solve_captcha as _solve_vlm


def solve_captcha_bytes(image_bytes: bytes) -> str | None:
    """识别字符/算式验证码。返回答案字符串；识别失败返回 None。"""
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        f.write(image_bytes)
        tmp = Path(f.name)
    try:
        return _solve_vlm(tmp)
    except Exception as ex:
        print(f"[captcha_tool] solve 失败: {ex}")
        return None
    finally:
        tmp.unlink(missing_ok=True)


def solve_captcha_file(image_path: str | Path) -> str | None:
    p = Path(image_path)
    if not p.exists():
        print(f"[captcha_tool] 文件不存在: {p}")
        return None
    try:
        return _solve_vlm(p)
    except Exception as ex:
        print(f"[captcha_tool] solve 失败: {ex}")
        return None


def is_available() -> bool:
    """检查 VLM 后端是否可用（openai 包 + API key）。"""
    import os
    try:
        import openai  # noqa: F401
        return bool(os.getenv("DASHSCOPE_API_KEY"))
    except ImportError:
        return False


def register_captcha_action_for_browser_use(controller, browser_session):
    """TODO(M2): 把 solve_captcha 注册成 browser-use Controller 的自定义 action。"""
    _ = controller, browser_session
    raise NotImplementedError(
        "register_captcha_action_for_browser_use 占位；som_runner M2 一起实现"
    )