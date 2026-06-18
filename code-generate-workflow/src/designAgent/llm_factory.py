"""
designAgent.llm_factory · 统一构造 LLM 客户端（自动选择协议）
===============================================================

根据模型名自动选择协议：
- Claude 系列（claude-*）→ ChatAnthropic（Anthropic 原生协议）
- Qwen/其他（qwen*, gpt*, 等）→ ChatOpenAI（OpenAI 兼容协议）

原因：
- Claude 在 Anthropic 协议下走 tool use 强制结构化输出，避免 prose+JSON 问题
- Qwen 等国产模型只支持 OpenAI 协议，Anthropic 端点会 404

读取（与既有 .env 兼容）：
    DASHSCOPE_API_KEY
    DASHSCOPE_BASE_URL   (末尾 /v1 的处理因协议而异)
    DASHSCOPE_MODEL
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_BROWSER_USE_ADDED = False


def _ensure_browser_use_importable() -> None:
    global _BROWSER_USE_ADDED
    if _BROWSER_USE_ADDED:
        return
    project_root = Path(__file__).resolve().parent.parent.parent
    bu_path = project_root / "browser-use"
    if bu_path.exists() and str(bu_path) not in sys.path:
        sys.path.insert(0, str(bu_path))
    _BROWSER_USE_ADDED = True


def _is_claude_model(model_name: str) -> bool:
    """判断是否为 Claude 系列模型（支持 Anthropic 协议）。"""
    return model_name.lower().startswith("claude-")


def _is_reasoning_model(model_name: str) -> bool:
    """判断是否为 reasoning 模型（输出会包含 reasoning_tokens，吃掉 max_completion_tokens 配额）。

    这类模型默认 4096 token 上限会被推理过程消耗光，content 被截断。需要给一个更大的兜底值。
    """
    name = model_name.lower()
    return (
        name.startswith("mimo-")  # mimo-v2.5 / mimo-v2.5-pro 等
        or name.startswith("o1")
        or name.startswith("o3")
        or name.startswith("o4")
        or name.startswith("gpt-5")
        or "thinking" in name
    )


def _normalize_base_url(raw: str, for_anthropic: bool = False) -> str:
    """规范化 base_url。
    Anthropic 协议：去掉末尾 /v1（SDK 自动拼 /v1/messages）
    OpenAI 协议：保留 /v1（OpenAI SDK 需要完整路径）
    """
    url = raw.rstrip("/")
    if for_anthropic and url.endswith("/v1"):
        url = url[:-3]
    return url


def get_chat_model(
    *,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    temperature: float = 0.0,
    max_completion_tokens: int | None = None,
    # OpenAI-only 兼容开关；Anthropic 路径下无意义，保留签名兼容现有调用方
    dont_force_structured_output: bool = True,  # noqa: ARG001
    add_schema_to_system_prompt: bool = True,  # noqa: ARG001
):
    """构造 LLM 实例（自动选择 Anthropic 或 OpenAI 协议）。"""
    _ensure_browser_use_importable()

    # 优先级：函数参数 > 环境变量 > system.yaml
    key = api_key or os.getenv("DASHSCOPE_API_KEY")
    raw_url = base_url or os.getenv("DASHSCOPE_BASE_URL")
    mdl = model or os.getenv("DASHSCOPE_MODEL")

    if not all([key, raw_url, mdl]):
        try:
            from .config_loader import load_system_config
            sys_cfg = load_system_config().get("llm", {})
            key = key or sys_cfg.get("api_key")
            raw_url = raw_url or sys_cfg.get("base_url")
            mdl = mdl or sys_cfg.get("model")
        except Exception:
            pass

    raw_url = raw_url or "https://mydamoxing.cn/v1"
    mdl = mdl or "claude-opus-4-7"

    if not key:
        raise RuntimeError(
            "未找到 DASHSCOPE_API_KEY，请检查项目根 .env 是否被加载。"
        )

    if _is_claude_model(mdl):
        # Claude 系列 → Anthropic 协议
        from browser_use import ChatAnthropic  # noqa: PLC0415

        url = _normalize_base_url(raw_url, for_anthropic=True)
        llm = ChatAnthropic(
            model=mdl,
            api_key=key,
            base_url=url,
            temperature=temperature,
            max_tokens=max_completion_tokens or 8192,
            timeout=120,
        )
        setattr(llm, "max_completion_tokens", max_completion_tokens or 8192)
        return llm
    else:
        # Qwen/GPT/其他 → OpenAI 兼容协议
        from browser_use import ChatOpenAI  # noqa: PLC0415

        url = _normalize_base_url(raw_url, for_anthropic=False)
        # 确保末尾有 /v1（如果原始 URL 没有的话，OpenAI SDK 需要）
        if not url.endswith("/v1"):
            url = url + "/v1"

        # reasoning 模型（mimo / o-series / gpt-5 / *thinking*）：
        # 1) browser-use 默认 4096 token 上限会被推理消耗光，给个更大的兜底值
        # 2) 这类模型对 OpenAI `response_format=json_schema` 兼容性差，
        #    会反复输出格式不合规导致 max_failures 强制 done。
        #    切换为「自由输出 + schema 写进 system prompt + 从文本抽 JSON」模式
        is_reasoning = _is_reasoning_model(mdl)
        effective_max = max_completion_tokens
        if effective_max is None and is_reasoning:
            effective_max = 32768

        llm = ChatOpenAI(
            model=mdl,
            api_key=key,
            base_url=url,
            temperature=temperature,
            max_completion_tokens=effective_max,
            timeout=120.0,
            # reasoning 模型禁用 response_format 强约束，改用 schema-in-prompt
            dont_force_structured_output=is_reasoning,
            add_schema_to_system_prompt=is_reasoning,
        )
        return llm


def describe_config() -> dict:
    """调试用：返回当前 LLM 配置快照（API key 脱敏）。"""
    key = os.getenv("DASHSCOPE_API_KEY") or ""
    raw_url = os.getenv("DASHSCOPE_BASE_URL", "https://mydamoxing.cn/v1")
    mdl = os.getenv("DASHSCOPE_MODEL", "claude-opus-4-7")

    if _is_claude_model(mdl):
        provider = "anthropic-native"
        url = _normalize_base_url(raw_url, for_anthropic=True)
    else:
        provider = "openai-compatible"
        url = _normalize_base_url(raw_url, for_anthropic=False)

    return {
        "provider": provider,
        "model": mdl,
        "base_url": url,
        "api_key": (key[:6] + "..." + key[-4:]) if len(key) > 12 else "<unset>",
    }
