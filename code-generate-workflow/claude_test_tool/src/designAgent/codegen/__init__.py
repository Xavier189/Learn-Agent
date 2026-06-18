"""
codegen 包惰性导出（PEP 562 __getattr__）。

为什么：`judge.py` 顶层 import 了 `browser_use.llm`，如果这里 eager 导入所有
子模块（旧版做法），任何 `import designAgent.codegen` 都会连锁拉 browser_use。
这让 replay_step_cli 之类只想跑纯 Playwright 回放的瘦入口被迫扛上整个 LLM 栈。

改成 __getattr__ 之后：
- `from designAgent.codegen import write_flow` 仍可用（按需触发 flow_writer 导入）
- `from designAgent.codegen.replayer import replay_in_sandbox` 完全不碰 judge

公共 API 与旧版一致；只是触发时机变成首次访问。
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

_LAZY_ATTRS: dict[str, str] = {
    "write_flow": ".flow_writer",
    "write_step": ".flow_writer",
    "resolve_locator": ".locator_resolver",
    "translate_action": ".action_translator",
    "synth_step_code": ".synthesizer",
    "replay_in_sandbox": ".replayer",
    "is_playwright_available": ".replayer",
    "judge_replay": ".judge",
}

__all__ = list(_LAZY_ATTRS.keys())


def __getattr__(name: str) -> Any:
    if name in _LAZY_ATTRS:
        module = import_module(_LAZY_ATTRS[name], __name__)
        value = getattr(module, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(__all__) | set(globals().keys()))


if TYPE_CHECKING:
    # 让静态类型检查器仍能解析这些名字（运行时不执行）
    from .flow_writer import write_flow, write_step
    from .judge import judge_replay
    from .locator_resolver import resolve_locator
    from .action_translator import translate_action
    from .synthesizer import synth_step_code
    from .replayer import replay_in_sandbox, is_playwright_available
