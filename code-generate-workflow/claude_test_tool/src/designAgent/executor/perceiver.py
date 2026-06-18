"""
designAgent.executor.perceiver · 一次感知 = 采样 + SoM 标注 + 页面反馈
====================================================================

直接复用 autoResearch/labE00：
  - capture()  → llm_dom + selector_map + outer_html + ax_tree + screenshot
                 + screenshot_som.png（capture 内部已会调 draw_som）
                 + meta.json（含 CDP 真值 DPR）
  - page_feedback() → 采集页面通知/提示/空状态文本，落盘 page_feedback.txt

对应 DESIGN.md §4.2 step1。

落盘目录约定（v0.2）：
    artifacts/<flow_id>/subtasks/<subtask_id>/steps/<step_ordinal:03d>/
        screenshot.png
        screenshot_som.png   ← 给 LLM 看的（也是用户排查问题时看的）
        selector_map.json
        outer_html.html
        ax_tree.json
        meta.json
        llm_dom.txt
        page_feedback.txt    ← 页面通知/提示/空状态文本（v0.2 新增）
"""

from __future__ import annotations

import sys
from pathlib import Path

# labE00 在 src/autoResearch 下；run.py 已注入 sys.path[src]，这里再保险一次
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_SRC_DIR = _PROJECT_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))


def _step_out_dir(artifacts_dir: Path, subtask_id: str, step_ordinal: int) -> Path:
    return (
        artifacts_dir
        / "subtasks"
        / subtask_id
        / "steps"
        / f"{step_ordinal:03d}"
    )


# JS 采集页面通知/提示/空状态文本的脚本
# 采集策略：
#   1. ant-design / element-ui 等组件库的消息/通知组件
#   2. 通用 alert / toast / snackbar 容器
#   3. 空状态描述文本
#   4. 表单校验错误提示
_PAGE_FEEDBACK_JS = """
(() => {
  const texts = [];
  const seen = new Set();

  function add(text) {
    const t = (text || '').trim();
    if (t && t.length < 500 && !seen.has(t)) {
      seen.add(t);
      texts.push(t);
    }
  }

  // 1. ant-design 消息/通知
  document.querySelectorAll(
    '.ant-message-notice, .ant-notification-notice, ' +
    '.ant-alert-message, .ant-alert-description, ' +
    '.ant-empty-description, .ant-result-title, .ant-result-subtitle, ' +
    '.ant-form-item-explain-error'
  ).forEach(el => add(el.textContent));

  // 2. element-ui 消息/通知
  document.querySelectorAll(
    '.el-message, .el-notification, ' +
    '.el-alert__title, .el-alert__description, ' +
    '.el-empty__description, ' +
    '.el-form-item__error'
  ).forEach(el => add(el.textContent));

  // 3. 通用 toast / snackbar / alert
  document.querySelectorAll(
    '[class*="toast"], [class*="Toast"], ' +
    '[class*="snackbar"], [class*="Snackbar"], ' +
    '[class*="notification"] p, [class*="Notification"] p, ' +
    '[role="alert"], [role="status"]'
  ).forEach(el => add(el.textContent));

  // 4. 空状态通用
  document.querySelectorAll(
    '[class*="empty"] p, [class*="Empty"] p, ' +
    '[class*="no-data"], [class*="noData"]'
  ).forEach(el => add(el.textContent));

  return texts;
})()
"""


async def _collect_page_feedback(browser_session) -> str | None:
    """采集当前页面的通知/提示/空状态文本。

    在 capture() 之后调用，此时页面已反映上一步操作的结果。
    返回换行分隔的文本，若无任何反馈则返回 None。
    """
    try:
        page = browser_session.context.pages[0] if browser_session.context.pages else None
        if page is None:
            return None
        results = await page.evaluate(_PAGE_FEEDBACK_JS)
        if results and isinstance(results, list):
            return '\n'.join(results) or None
        return None
    except Exception:
        # 采集失败不应阻断主流程
        return None


async def perceive(
    browser_session,
    *,
    subtask_id: str,
    step_ordinal: int,
    artifacts_dir: Path,
) -> Path:
    """捕获当前页面的一帧，含 SoM 标注图。

    Parameters
    ----------
    browser_session : browser_use.BrowserSession
    subtask_id      : 归属的 subtask id（T01 / T02 ...）
    step_ordinal    : 该 subtask 内的步序号（1-based）
    artifacts_dir   : flow 根目录（artifacts/<flow_id>）

    Returns
    -------
    Path : 本次采样的目录（含 screenshot_som.png 等）
    """
    from autoResearch.labE00.capture import capture  # noqa: PLC0415

    out_dir = _step_out_dir(artifacts_dir, subtask_id, step_ordinal)
    out_dir.mkdir(parents=True, exist_ok=True)

    # labE00.capture 签名：(browser_session, page_name, run, out_dir)
    #   - page_name: 任意标识，给 meta.json 用，这里用 subtask_id
    #   - run:       run 序号，这里用 step_ordinal
    #   - 内部会调用 draw_som()，自动产出 screenshot_som.png
    await capture(
        browser_session,
        page_name=subtask_id,
        run=step_ordinal,
        out_dir=out_dir,
    )

    # v0.2: 补采页面通知/提示/空状态文本
    # 在 capture() 之后调用，browser_session 仍持有 page 引用，
    # 此时页面已反映上一步操作的结果
    feedback = await _collect_page_feedback(browser_session)
    if feedback:
        (out_dir / "page_feedback.txt").write_text(feedback, encoding="utf-8")

    return out_dir