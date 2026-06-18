"""
designAgent · planner LIVE 测试（会真实调用 LLM）
==================================================

跑前提条件：
  - 项目根 .env 里有 DASHSCOPE_API_KEY / DASHSCOPE_BASE_URL / DASHSCOPE_MODEL
  - 网络可达火山方舟

跑法：
    python src\designAgent\tests\test_planner_live.py

会消耗少量 token；冒烟阶段单跑，不进 CI。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent  # myAgent/
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "browser-use"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env")

from designAgent.llm_factory import describe_config  # noqa: E402
from designAgent.planner.planner import plan_from_prompt  # noqa: E402


def main() -> None:
    print("LLM 配置:", describe_config())
    print()

    cases = [
        {
            "user_prompt": "登录言犀并进入工作台首页",
            "flow_id": "live_login",
            "start_url": "https://yxka-open.jd.com/signin",
        },
        # 想再加一例可以打开：
        # {
        #     "user_prompt": "登录后创建一个名为「测试主播」的数字人",
        #     "flow_id": "live_create",
        #     "start_url": "https://yxka-open.jd.com/signin",
        # },
    ]

    for c in cases:
        print(f"=== {c['flow_id']} ===")
        print("user_prompt :", c["user_prompt"])
        print("start_url   :", c["start_url"])

        plan = plan_from_prompt(
            c["user_prompt"], flow_id=c["flow_id"], start_url=c["start_url"]
        )

        print(f"-> 拆出 {len(plan.subtasks)} 个 subtask")
        for st in plan.subtasks:
            print(f"   [{st.id}] {st.goal}")
            v = st.verify
            details = []
            if v.url_contains:
                details.append(f"url~{v.url_contains}")
            if v.visible_texts:
                details.append(f"text={v.visible_texts}")
            if v.element_present:
                details.append(f"elem={v.element_present}")
            if v.custom_js:
                details.append("js=…")
            print(f"        verify: {' / '.join(details) or '<empty!>'}")

        print("---- 完整 Plan JSON ----")
        print(json.dumps(plan.model_dump(mode="json"), ensure_ascii=False, indent=2))
        print()

    print("========== LIVE PLANNER OK ==========")


if __name__ == "__main__":
    main()