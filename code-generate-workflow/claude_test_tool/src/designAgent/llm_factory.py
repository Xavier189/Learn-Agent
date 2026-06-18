"""
designAgent.llm_factory · 统一构造 LLM 客户端
==================================================

所有需要 LLM 的模块（planner / som_runner / 未来的 self-heal）都从这里拿实例，
避免每个模块各自读 .env、各自传参数。

读取（与 src/loginWithPrompt/login.py、src/autoResearch/explore.py 一致）：
    DASHSCOPE_API_KEY
    DASHSCOPE_BASE_URL   (默认 https://dashscope.aliyuncs.com/compatible-mode/v1)
    DASHSCOPE_MODEL      (默认 qwen3.6-plus)

用法:
    from designAgent.llm_factory import get_chat_model
    llm = get_chat_model()                        # 默认 temperature=0
    llm = get_chat_model(temperature=0.2)         # 自定义
    llm = get_chat_model(model="doubao-seed-...")  # 覆盖模型
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_BROWSER_USE_ADDED = False


def _ensure_browser_use_importable() -> None:
    """保证 `from browser_use import ChatOpenAI` 能 work（submodule 形式引入）。"""
    global _BROWSER_USE_ADDED
    if _BROWSER_USE_ADDED:
        return
    project_root = Path(__file__).resolve().parent.parent.parent  # myAgent/
    bu_path = project_root / "browser-use"
    if bu_path.exists() and str(bu_path) not in sys.path:
        sys.path.insert(0, str(bu_path))
    _BROWSER_USE_ADDED = True


def get_chat_model(
    *,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    temperature: float = 0.0,
    dont_force_structured_output: bool = True,
    add_schema_to_system_prompt: bool = True,
):
    """构造一个 browser_use.ChatOpenAI 实例。

    参数缺省 → 从环境变量读取。
    """
    _ensure_browser_use_importable()
    from browser_use import ChatOpenAI  # noqa: PLC0415

    key = api_key or os.getenv("DASHSCOPE_API_KEY")
    url = base_url or os.getenv(
        "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    mdl = model or os.getenv("DASHSCOPE_MODEL", "qwen3.6-plus")

    if not key:
        raise RuntimeError(
            "未找到 DASHSCOPE_API_KEY，请检查项目根 .env 是否被加载。"
        )

    return ChatOpenAI(
        model=mdl,
        api_key=key,
        base_url=url,
        temperature=temperature,
        dont_force_structured_output=dont_force_structured_output,
        add_schema_to_system_prompt=add_schema_to_system_prompt,
    )


def describe_config() -> dict:
    """调试用：返回当前 LLM 配置快照（API key 脱敏）。"""
    key = os.getenv("DASHSCOPE_API_KEY") or ""
    return {
        "model": os.getenv("DASHSCOPE_MODEL", "qwen3.6-plus"),
        "base_url": os.getenv(
            "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
        ),
        "api_key": (key[:6] + "..." + key[-4:]) if len(key) > 12 else "<unset>",
    }