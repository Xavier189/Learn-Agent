"""
designAgent.codegen.synthesizer · 用 LLM 合成可独立运行的 Playwright 脚本
=========================================================================

输入：SubtaskEvidence（探索期采集的全部证据）+ 失败上下文（可选，用于迭代）
输出：一份 Python 源码字符串，唯一对外接口是 `async def run(page, env)`，
      不依赖 LLM、不依赖 browser-use，完全确定性。

设计原则：
  - LLM 只接管"如何把 evidence 翻译成代码"，不接管业务判断
  - 保留 evidence 的完整性 —— 让 LLM 自己判断重试/去回头路
  - secret 占位符 <secret>KEY</secret> 必须翻译为 env['KEY']
"""

from __future__ import annotations

import re
from pathlib import Path

from ..llm_factory import get_chat_model
from ..schemas import SubtaskEvidence

PROMPT_DIR = Path(__file__).parent / "prompts"
SYSTEM_PROMPT_PATH = PROMPT_DIR / "synth_system.md"

_FENCE_RE = re.compile(r"^```(?:python|py)?\s*\n?", flags=re.MULTILINE)
_FENCE_END_RE = re.compile(r"\n?```\s*$", flags=re.MULTILINE)


def _load_system_prompt() -> str:
    if not SYSTEM_PROMPT_PATH.exists():
        raise FileNotFoundError(f"找不到 synthesizer system prompt: {SYSTEM_PROMPT_PATH}")
    return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")


def _strip_code_fences(text: str) -> str:
    """LLM 经常把 Python 代码包在 ```python ... ``` 围栏里——剥掉。"""
    text = text.strip()
    text = _FENCE_RE.sub("", text, count=1)
    text = _FENCE_END_RE.sub("", text, count=1)
    return text.strip()


def _load_dom_summary(path: Path | None) -> str:
    """读简化 DOM 文本（llm_dom.txt），最多保留前 4KB。"""
    if not path or not Path(path).exists():
        return "(无简化 DOM 文本)"
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"(读取 DOM 文本失败: {e})"
    if len(text) > 4000:
        return text[:4000] + "\n... (truncated)"
    return text


def _build_evidence_brief(evidence: SubtaskEvidence) -> str:
    """把 SubtaskEvidence 渲染成给合成 LLM 看的紧凑文本。

    关键点：列出每个 step 的 actions 序列 + 每个 action 的目标元素富信息
    （ax_name / xpath / placeholder / id / class / bounds），让 LLM 决定
    locator 写法。
    """
    lines: list[str] = []
    lines.append("=== Subtask Context ===")
    lines.append(f"id        : {evidence.subtask_id}")
    lines.append(f"goal      : {evidence.goal}")
    if evidence.preconditions:
        lines.append(f"preconds  : {' / '.join(evidence.preconditions)}")
    if evidence.success_signal:
        lines.append(f"signal    : {evidence.success_signal}")
    lines.append(f"start_url : {evidence.start_url or '(none)'}")
    lines.append(f"final_url : {evidence.final_url}")
    if evidence.sensitive_keys:
        lines.append(f"secrets   : {evidence.sensitive_keys} （在脚本里用 env['KEY']）")

    lines.append("")
    lines.append("=== Action Trace（按发生顺序） ===")
    global_idx = 0
    for s in evidence.steps:
        lines.append(
            f"\n[step {s.step_index}]  url_before={s.state_url_before}  "
            f"url_after={s.state_url_after}"
        )
        if s.llm_eval:
            lines.append(f"  eval     : {s.llm_eval}")
        if s.llm_thought:
            thought = s.llm_thought[:200]
            lines.append(f"  thought  : {thought}")
        if s.page_feedback:
            lines.append(f"  feedback : {s.page_feedback[:300]}")

        for a in s.actions:
            global_idx += 1
            lines.append(f"  ▶ #{global_idx} {a.name}  args={a.args}  is_secret={a.is_secret}")
            if a.error:
                lines.append(f"     ⚠ error: {a.error}")
            if a.extracted_content:
                lines.append(f"     extracted: {a.extracted_content[:200]}")
            if a.long_term_memory:
                lines.append(f"     memory   : {a.long_term_memory[:200]}")
            ie = a.interacted_element
            if ie:
                attrs = ie.get("attributes") or {}
                bounds = ie.get("bounds") or {}
                ax = ie.get("ax_name")
                lines.append(
                    "     target: "
                    f"node={ie.get('node_name')!r}  "
                    f"ax_name={ax!r}  "
                    f"xpath={ie.get('x_path')!r}"
                )
                # 关键属性单独列出，便于 LLM 选 locator
                key_attrs = {
                    k: attrs[k]
                    for k in (
                        "id",
                        "name",
                        "type",
                        "placeholder",
                        "aria-label",
                        "role",
                        "class",
                        "value",
                        "title",
                    )
                    if k in attrs and attrs[k]
                }
                if key_attrs:
                    lines.append(f"     attrs : {key_attrs}")
                if bounds:
                    lines.append(
                        f"     bbox  : x={bounds.get('x'):.0f} y={bounds.get('y'):.0f} "
                        f"w={bounds.get('width'):.0f} h={bounds.get('height'):.0f}"
                    )

    return "\n".join(lines)


async def synth_step_code(
    evidence: SubtaskEvidence,
    *,
    last_failure: dict | None = None,
    llm=None,
    preceding_code: str | None = None,
) -> str:
    """调 LLM 合成一份 step 脚本。

    Parameters
    ----------
    evidence        : SubtaskEvidence — 由 som_runner 落盘
    last_failure    : dict | None — 上一轮回放/裁判的失败信息
    llm             : 可选的 ChatModel
    preceding_code  : str | None — 前序 subtask 的固化脚本源码。
                       T02+ 合成时传入，让 LLM 参考前序代码，生成包含前序操作的完整脚本。
    """
    from browser_use.llm import SystemMessage, UserMessage  # noqa: PLC0415

    if llm is None:
        llm = get_chat_model()

    system_text = _load_system_prompt()
    evidence_brief = _build_evidence_brief(evidence)

    # 取第一个 step 的 DOM 摘要给 LLM 一个视觉化参考
    first_step = evidence.steps[0] if evidence.steps else None
    dom_excerpt = _load_dom_summary(
        first_step.pre_dom_summary_path if first_step else None
    )

    user_parts: list[str] = [
        evidence_brief,
        "",
        "=== 第一帧 DOM 简化文本（供选择 locator 参考）===",
        dom_excerpt,
    ]

    # 前序脚本参考：T02 合成时带上 T01 的代码，让 LLM 生成包含登录+当前操作的完整脚本
    if preceding_code:
        user_parts.append("")
        user_parts.append("=== 前序 subtask 的固化脚本（请在此基础上继续编写，生成包含前序操作的完整脚本）===")
        user_parts.append(preceding_code[-3000:])  # 截尾防超长

    if last_failure:
        user_parts.append("")
        user_parts.append("=== 上一次合成的失败原因（请避免重复犯错） ===")
        user_parts.append(f"phase : {last_failure.get('phase')}")
        detail = last_failure.get("detail") or last_failure.get("reason") or ""
        if detail:
            user_parts.append(f"detail: {detail[:1500]}")
        tb = last_failure.get("traceback")
        if tb:
            user_parts.append("traceback (tail):")
            user_parts.append(tb[-1500:])
        prev_code = last_failure.get("previous_code")
        if prev_code:
            user_parts.append("previous_code (tail):")
            user_parts.append(prev_code[-1500:])

    user_parts.append("")
    user_parts.append(
        "请严格按 system 里的契约输出**纯 Python 源码**："
        "包含必要 import、唯一一个 `async def run(page: Page, env: dict[str, str]) -> None`，"
        "不要 markdown 围栏、不要解释。"
    )
    user_text = "\n".join(user_parts)

    resp = await llm.ainvoke(
        [
            SystemMessage(content=system_text),
            UserMessage(content=user_text),
        ]
    )
    raw = (resp.completion or "").strip()
    if not raw:
        raise RuntimeError("synthesizer LLM 返回为空")

    code = _strip_code_fences(raw)

    # 基本健全性检查
    if "async def run" not in code:
        raise RuntimeError(
            f"synthesizer 输出未包含 `async def run`：\n----RAW----\n{raw[:600]}\n-----------"
        )

    # ast 校验：确保语法正确且函数体非空（防止 LLM 多轮退化输出空函数）
    _validate_code_syntax(code)

    return code


def _validate_code_syntax(code: str) -> None:
    """用 ast.parse 校验合成代码的语法正确性和函数体非空。"""
    import ast  # noqa: PLC0415

    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise RuntimeError(f"synthesizer 输出有语法错误: {e}") from e

    # 找到 async def run 函数，检查 body 不是只有 pass / docstring
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "run":
            real_stmts = [
                s
                for s in node.body
                if not (
                    isinstance(s, ast.Pass)
                    or (isinstance(s, ast.Expr) and isinstance(s.value, (ast.Constant, ast.Str)))
                )
            ]
            if not real_stmts:
                raise RuntimeError(
                    "synthesizer 输出的 run() 函数体为空（只有 pass 或 docstring）"
                )
            return
    raise RuntimeError("synthesizer 输出中未找到 async def run 函数定义")


def synth_step_to_file(
    evidence: SubtaskEvidence,
    *,
    out_dir: Path,
    iteration: int = 1,
    last_failure: dict | None = None,
    llm=None,
) -> Path:
    """同步包装：调 synth_step_code 写入 out_dir/step_<id>_iter_<N>.py 并返回路径。

    注意：本函数仍然依赖 asyncio.run 内部的 LLM 调用，外部应放在 async 函数里
    用 await synth_step_code 直接拿源码而不是用这个包装。
    """
    raise NotImplementedError("使用 await synth_step_code(...) 然后自行写文件")