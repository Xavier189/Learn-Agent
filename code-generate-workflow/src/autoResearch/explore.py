"""
browser-use 探索路径输出 Demo
================================

目标：只给出「粗糙的业务目标」，让 Agent 自动探索网页，并把每一步的：
  - 当前 URL / 标题
  - 浏览器给 LLM 看的「简化 DOM」（带交互索引的伪 HTML）
  - LLM 的 thinking / evaluation_previous_goal / memory / next_goal
  - LLM 选择执行的 action 列表（含参数）
  - 实际交互的 DOM 元素（xpath、tag、属性、文本、bbox 等）
  - 截图路径
  - action 执行结果（extracted_content / error / long_term_memory）

全部落盘到 artifacts/<timestamp>/ 目录下，供后续「自动化路径学习」用。

关键扩展点（browser-use 暴露的）：
  1. Agent(register_new_step_callback=...)   -> 每步 LLM 出决策后回调
       回调签名: (browser_state_summary, agent_output, step_number)
  2. Agent(register_done_callback=...)       -> 跑完回调（拿 AgentHistoryList）
  3. agent.run(on_step_start=..., on_step_end=...)  -> 通用 hook
  4. agent.history.save_to_file(path)        -> 一键 dump 全部历史为 JSON
  5. agent.history.model_actions()/model_thoughts()/urls()/action_history()
     /screenshot_paths()/extracted_content() 等便捷查询方法

运行：
    cd src/autoResearch
    python explore.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

# ---------- 路径 / 依赖 ----------

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent  # myAgent/
sys.path.insert(0, str(PROJECT_ROOT / "browser-use"))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from browser_use import Agent, BrowserSession, ChatOpenAI  # noqa: E402
from browser_use.agent.views import AgentHistoryList, AgentOutput  # noqa: E402
from browser_use.browser.views import BrowserStateSummary  # noqa: E402


# ---------- 配置 ----------

API_KEY = os.getenv("DASHSCOPE_API_KEY")
BASE_URL = os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
MODEL = os.getenv("DASHSCOPE_MODEL", "qwen3.6-plus")

# 粗糙的业务目标 —— 不给具体 selector / 步骤
ROUGH_TASK = """
请在 JD 营销开放平台完成登录并进入外呼工作台。
- 登录页: https://yxka-open.jd.com/signin
- 账号: agentClaw
- 密码: Aa123456
- 验证码是数学题时，算出结果填入
- 登录后进入外呼工作台并观察页面，报告你看到的关键 UI 区域
你要自己探索如何操作，不要依赖我给的具体步骤。
"""

RUN_DIR = PROJECT_ROOT / "src" / "autoResearch" / "artifacts" / datetime.now().strftime("%Y%m%d_%H%M%S")
STEPS_DIR = RUN_DIR / "steps"
DOM_DIR = RUN_DIR / "dom"
SCREENSHOT_DIR = RUN_DIR / "screenshots"
for d in (STEPS_DIR, DOM_DIR, SCREENSHOT_DIR):
    d.mkdir(parents=True, exist_ok=True)


# ---------- 回调：每步落盘 ----------

def _dump_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


async def on_new_step(
    browser_state: BrowserStateSummary,
    agent_output: AgentOutput,
    step_number: int,
) -> None:
    """browser-use 每完成一步 LLM 决策就回调这里。"""
    step_tag = f"step_{step_number:03d}"

    # 1) 简化 DOM（LLM 实际看到的伪 HTML，带 [index] 交互标记）
    try:
        llm_dom = browser_state.dom_state.llm_representation()
    except Exception as e:
        llm_dom = f"<failed to serialize dom: {e}>"
    (DOM_DIR / f"{step_tag}.llm.txt").write_text(llm_dom, encoding="utf-8")

    # 2) selector_map：index -> DOMElement 的详细信息（xpath / attrs / bbox）
    selector_map_dump: dict[int, dict] = {}
    for idx, node in (browser_state.dom_state.selector_map or {}).items():
        try:
            selector_map_dump[idx] = {
                "tag": node.node_name,
                "xpath": getattr(node, "xpath", None),
                "attributes": getattr(node, "attributes", None),
                "ax_name": getattr(node.ax_node, "name", None) if getattr(node, "ax_node", None) else None,
            }
        except Exception as e:
            selector_map_dump[idx] = {"error": str(e)}
    _dump_json(DOM_DIR / f"{step_tag}.selector_map.json", selector_map_dump)

    # 3) 当前页面基础信息
    page_meta = {
        "step": step_number,
        "url": browser_state.url,
        "title": browser_state.title,
        "tabs": [t.model_dump() for t in browser_state.tabs],
        "pixels_above": browser_state.pixels_above,
        "pixels_below": browser_state.pixels_below,
    }

    # 4) LLM 的思考与动作
    brain = {
        "thinking": agent_output.thinking,
        "evaluation_previous_goal": agent_output.evaluation_previous_goal,
        "memory": agent_output.memory,
        "next_goal": agent_output.next_goal,
    }
    actions = [a.model_dump(exclude_none=True, mode="json") for a in agent_output.action]

    _dump_json(
        STEPS_DIR / f"{step_tag}.json",
        {"page": page_meta, "brain": brain, "actions": actions},
    )

    # 5) 控制台轻量日志
    goal = (agent_output.next_goal or "").strip().replace("\n", " ")[:80]
    act_names = [list(a.keys())[0] for a in actions if a]
    print(f"[step {step_number:03d}] {browser_state.url[:60]}  -> {act_names}  | {goal}")


async def on_done(history: AgentHistoryList) -> None:
    """跑完整体落盘。"""
    # 官方提供的一键 dump：完整的 model_output + action + state + 截图路径
    history.save_to_file(RUN_DIR / "history.json")

    # 再额外落一份「人类友好」的路径摘要
    summary = {
        "num_steps": history.number_of_steps(),
        "duration_seconds": history.total_duration_seconds(),
        "is_done": history.is_done(),
        "is_successful": history.is_successful(),
        "final_result": history.final_result(),
        "urls": history.urls(),
        "action_names": history.action_names(),
        "errors": history.errors(),
        "extracted_content": history.extracted_content(),
        # action_history: 每步的 action + interacted_element + long_term_memory
        "action_history": history.action_history(),
    }
    _dump_json(RUN_DIR / "summary.json", summary)

    # 截图路径（如果 Agent 配置了存盘）
    _dump_json(RUN_DIR / "screenshot_paths.json", history.screenshot_paths())

    print(f"\n✅ 全部产物写入: {RUN_DIR}")


# ---------- 主流程 ----------

async def main() -> None:
    if not API_KEY:
        raise SystemExit("请在 .env 设置 DASHSCOPE_API_KEY")

    llm = ChatOpenAI(
        model=MODEL,
        api_key=API_KEY,
        base_url=BASE_URL,
        temperature=0.0,
        dont_force_structured_output=True,
        add_schema_to_system_prompt=True,
    )

    browser_session = BrowserSession(headless=False)

    agent = Agent(
        task=ROUGH_TASK,
        llm=llm,
        browser_session=browser_session,
        use_vision=True,
        max_actions_per_step=4,
        # === 核心：注册每步/完成回调，拿到探索路径 ===
        register_new_step_callback=on_new_step,
        register_done_callback=on_done,
    )

    print(f"产物目录: {RUN_DIR}")
    print("启动 Agent 自动探索...\n")
    await agent.run(max_steps=30)

    print("\n按 Enter 关闭...")
    try:
        input()
    except EOFError:
        pass


if __name__ == "__main__":
    asyncio.run(main())