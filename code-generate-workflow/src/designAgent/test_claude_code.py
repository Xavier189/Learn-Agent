"""
最小模块测试：单独验证 _codegen_via_claude_code 调用
用法：
    python -m src.designAgent.test_claude_code
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "browser-use"))
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from dotenv import load_dotenv
load_dotenv(PROJECT_ROOT / ".env")

from designAgent.schemas import Subtask


async def main():
    # 构造最小输入
    flow_id = "20260515_132251_jd_login_yxka"

    st = Subtask(
        id="T03",
        goal="进入客户详情，选择有可拨打客户的任务，点击绿色外呼按钮确认外呼成功，之后点击跟进按钮并在沟通小结填入态度积极",
        preconditions=["已进入包含客户详情、外呼电话、预约计划等字段的工作台页面"],
        verify={"success_signal": "外呼计时区域显示的时间不是00:00:00"},
        max_steps=40,
    )

    claude_workspace = Path(os.getenv(
        "CLAUDE_CODE_WORKSPACE",
        r"D:\Workspace\Projects\Test\claude_test_tool",
    ))
    artifacts_dir = claude_workspace / "artifacts" / flow_id
    steps_dir = artifacts_dir / "flows" / "steps"
    steps_dir.mkdir(parents=True, exist_ok=True)

    # 伪造 plan（只需要 flow_id）
    _flow_id = flow_id
    class FakePlan:
        flow_id = _flow_id

    # 伪造 config
    class FakeConfig:
        class constraints:
            codegen_mode = "claude_code"

    # 导入被测函数
    from designAgent.run import _codegen_via_claude_code

    print("=" * 60)
    print("[test] 最小模块测试 _codegen_via_claude_code")
    print(f"[test] flow_id={flow_id}")
    print(f"[test] subtask={st.id}")
    print(f"[test] claude_workspace={claude_workspace}")
    print(f"[test] artifacts_dir={artifacts_dir}")
    print("=" * 60)

    result = await _codegen_via_claude_code(
        st=st,
        idx=3,
        artifacts_dir=artifacts_dir,
        steps_dir=steps_dir,
        plan=FakePlan(),
        config=FakeConfig(),
        replay_env={
            "JD_YXKA_USERNAME": os.getenv("JD_YXKA_USERNAME", ""),
            "JD_YXKA_PASSWORD": os.getenv("JD_YXKA_PASSWORD", ""),
        },
    )

    print("=" * 60)
    print(f"[test] 结果: {'PASS' if result else 'FAIL'}")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())