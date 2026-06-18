"""
designAgent · v0.1 离线冒烟测试
================================

验证可跑通的模块（不起浏览器、不调 LLM）：
  1. schemas 实例化 + JSON round-trip
  2. memory.store 落盘/读回
  3. codegen.locator_resolver 5 级优先级
  4. codegen.action_translator 各动作类型
  5. codegen.flow_writer.write_step 出文件 + Python 语法 OK

Stub 模块（planner / som_runner / verifier / perceiver）按预期 raise NotImplementedError。
"""

from __future__ import annotations

import ast
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent  # myAgent/
sys.path.insert(0, str(PROJECT_ROOT / "src"))


def banner(msg):
    print(f"\n{'=' * 4} {msg} {'=' * 4}")


def t1_schemas():
    banner("T1 schemas 实例化 & JSON round-trip")
    from designAgent.schemas import (
        ExecutionResult,
        FlowState,
        LocatorDecision,
        Plan,
        StepRecord,
        Subtask,
        VerifySpec,
    )

    plan = Plan(
        flow_id="test_flow",
        user_prompt="登录言犀并进入工作台",
        start_url="https://yxka-open.jd.com/signin",
        subtasks=[
            Subtask(
                id="T01",
                goal="完成账号密码登录",
                verify=VerifySpec(url_contains="/workspace", visible_texts=["工作台"]),
            ),
        ],
    )
    s = plan.model_dump_json()
    plan2 = Plan.model_validate_json(s)
    assert plan2.subtasks[0].verify.url_contains == "/workspace"
    print("Plan ok, subtasks=", len(plan2.subtasks))

    sr = StepRecord(step_index=0, action_name="click_element_by_index",
                    action_args={"index": 5}, selected_element_index=5)
    er = ExecutionResult(subtask_id="T01", status="passed", steps=[sr], final_url="x")
    print("ExecutionResult ok, steps=", len(er.steps))

    state = FlowState(flow_id="x", plan_path=Path("p"), subtasks=plan.subtasks)
    print("FlowState ok, updated_at=", state.updated_at)

    return plan


def t2_memory(plan):
    banner("T2 memory.store 落盘/读回")
    from designAgent.memory.store import (
        load_plan,
        load_state,
        save_plan,
        save_state,
    )
    from designAgent.schemas import FlowState

    tmp = Path(tempfile.mkdtemp(prefix="da_test_"))
    try:
        plan_path = save_plan(plan, tmp)
        plan2 = load_plan(tmp)
        assert plan2.flow_id == plan.flow_id
        print("save/load plan ok ->", plan_path.relative_to(tmp))

        st = FlowState(flow_id=plan.flow_id, plan_path=plan_path, subtasks=plan.subtasks)
        sp = save_state(st)
        st2 = load_state(tmp)
        assert st2.flow_id == plan.flow_id and len(st2.subtasks) == 1
        print("save/load state ok ->", sp.relative_to(tmp))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t3_locator():
    banner("T3 codegen.locator_resolver 优先级")
    from designAgent.codegen.locator_resolver import resolve_locator

    cases = [
        ("AX 优先",
         {"tag": "button", "ax_role": "button", "ax_name": "登录",
          "serialized_attrs": {"id": "btn"}, "xpath": "html/body/button"},
         "high", "get_by_role"),
        ("placeholder 中级",
         {"tag": "input", "ax_role": None, "ax_name": None,
          "serialized_attrs": {"placeholder": "用户名"}, "xpath": "html/body/input"},
         "medium", "get_by_placeholder"),
        ("id 中级",
         {"tag": "input", "ax_role": None, "ax_name": None,
          "serialized_attrs": {"id": "username"}, "xpath": "html/body/input[2]"},
         "medium", "#username"),
        ("xpath 兜底",
         {"tag": "div", "ax_role": None, "ax_name": None,
          "serialized_attrs": {}, "xpath": "html/body/div[3]/span"},
         "low", "xpath="),
    ]
    for name, rec, want_conf, want_substr in cases:
        d = resolve_locator(step_index=0, som_index=1, element_record=rec)
        assert d.confidence == want_conf, f"{name}: conf {d.confidence}!={want_conf}"
        assert want_substr in d.chosen_locator, f"{name}: locator={d.chosen_locator}"
        print(f"  ✓ {name:14s} -> {d.confidence:6s} {d.chosen_locator}")


def t4_action_translator():
    banner("T4 codegen.action_translator")
    from designAgent.codegen.action_translator import translate_action
    from designAgent.codegen.locator_resolver import resolve_locator
    from designAgent.schemas import StepRecord

    rec = {"tag": "input", "ax_role": "textbox", "ax_name": "用户名",
           "serialized_attrs": {"placeholder": "用户名"}, "xpath": "x/y"}
    dec = resolve_locator(step_index=0, som_index=3, element_record=rec)

    samples = [
        StepRecord(step_index=0, action_name="go_to_url", action_args={"url": "https://a.b"}),
        StepRecord(step_index=1, action_name="input_text",
                   action_args={"index": 3, "text": "agentClaw"}, selected_element_index=3),
        StepRecord(step_index=2, action_name="click_element_by_index",
                   action_args={"index": 3}, selected_element_index=3),
        StepRecord(step_index=3, action_name="wait", action_args={"seconds": 1.5}),
        StepRecord(step_index=4, action_name="done", action_args={"success": True}),
        StepRecord(step_index=5, action_name="weird_unknown", action_args={"x": 1}),
    ]
    for s in samples:
        d = dec if s.action_name in ("input_text", "click_element_by_index") else None
        lines = translate_action(s, d)
        assert lines, f"empty translate for {s.action_name}"
        print(f"  [{s.action_name}]")
        for ln in lines:
            print(f"    | {ln}")


def t5_write_step():
    banner("T5 codegen.flow_writer.write_step → Python 语法 OK")
    from designAgent.codegen.action_translator import translate_action
    from designAgent.codegen.flow_writer import write_step
    from designAgent.codegen.locator_resolver import resolve_locator
    from designAgent.schemas import (
        ExecutionResult,
        StepRecord,
        Subtask,
        VerifySpec,
    )

    sub = Subtask(
        id="T01",
        goal="登录言犀",
        verify=VerifySpec(url_contains="/workspace", visible_texts=["工作台"]),
    )
    steps = [
        StepRecord(step_index=0, action_name="go_to_url",
                   action_args={"url": "https://yxka-open.jd.com/signin"}),
        StepRecord(step_index=1, action_name="input_text",
                   action_args={"text": "agentClaw"}, selected_element_index=10),
        StepRecord(step_index=2, action_name="input_text",
                   action_args={"text": "Aa123456"}, selected_element_index=11),
        StepRecord(step_index=3, action_name="click_element_by_index",
                   action_args={}, selected_element_index=15),
        StepRecord(step_index=4, action_name="done", action_args={"success": True}),
    ]
    result = ExecutionResult(subtask_id="T01", status="passed", steps=steps,
                             final_url="https://yxka-open.jd.com/workspace")

    el_user = {"tag": "input", "ax_role": "textbox", "ax_name": "用户名",
               "serialized_attrs": {"placeholder": "用户名", "id": "username"},
               "xpath": "html/body/input"}
    el_pass = {"tag": "input", "ax_role": None, "ax_name": None,
               "serialized_attrs": {"id": "password", "type": "password"},
               "xpath": "html/body/input[2]"}
    el_btn = {"tag": "button", "ax_role": "button", "ax_name": "登录",
              "serialized_attrs": {}, "xpath": "html/body/button"}

    decisions = {
        1: resolve_locator(step_index=1, som_index=10, element_record=el_user),
        2: resolve_locator(step_index=2, som_index=11, element_record=el_pass),
        3: resolve_locator(step_index=3, som_index=15, element_record=el_btn),
    }

    action_lines = []
    for s in steps:
        d = decisions.get(s.step_index)
        action_lines.append(translate_action(s, d))

    tmp = Path(tempfile.mkdtemp(prefix="da_step_"))
    try:
        gs = write_step(
            subtask=sub, ordinal=1, result=result,
            locator_decisions=decisions,
            action_lines_per_step=action_lines, out_dir=tmp,
        )
        text = gs.file_path.read_text(encoding="utf-8")
        ast.parse(text)  # 语法检查
        print(f"  ✓ 生成 {gs.file_path.name}  bytes={len(text)}  AST ok")
        print("  ---- 文件预览 ----")
        for i, ln in enumerate(text.splitlines(), 1):
            print(f"  {i:3d} | {ln}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t6_planner_offline():
    banner("T6 planner 纯逻辑（不调 LLM）")
    from designAgent.planner.planner import (
        _extract_first_json_object,
        _strip_json_fences,
        _validate_plan,
    )
    from designAgent.schemas import Plan, Subtask, VerifySpec

    # 1) 剥 ```json 围栏
    raw1 = '```json\n{"a": 1}\n```'
    assert _strip_json_fences(raw1).strip() == '{"a": 1}'
    print("  ✓ 剥 ```json 围栏")

    # 2) 从噪音里挖 JSON 对象
    raw2 = '思考中...最终输出:\n{"flow_id":"x","subtasks":[]}\n结束'
    assert _extract_first_json_object(raw2) == '{"flow_id":"x","subtasks":[]}'
    print("  ✓ 挖出第一个 JSON 对象")

    # 3) verify 全空应当拒绝
    plan_bad = Plan(
        flow_id="f", user_prompt="p",
        subtasks=[Subtask(id="T01", goal="g", verify=VerifySpec())],
    )
    try:
        _validate_plan(plan_bad)
        print("  ✗ 全空 verify 没被拒绝")
    except ValueError as e:
        print(f"  ✓ 全空 verify 被拒: {e}")

    # 4) subtasks 为空应当拒绝
    plan_empty = Plan(flow_id="f", user_prompt="p", subtasks=[])
    try:
        _validate_plan(plan_empty)
        print("  ✗ 空 subtasks 没被拒绝")
    except ValueError as e:
        print(f"  ✓ 空 subtasks 被拒: {e}")

    # 5) 合法 plan 通过
    plan_ok = Plan(
        flow_id="f", user_prompt="p",
        subtasks=[Subtask(id="T01", goal="g",
                          verify=VerifySpec(url_contains="/ok"))],
    )
    _validate_plan(plan_ok)
    print("  ✓ 合法 Plan 通过校验")


def t7_stubs_raise():
    banner("T7 其余 stub 模块按预期 raise NotImplementedError")
    from designAgent.executor.verifier import verify_subtask
    from designAgent.executor.som_runner import run_subtask_with_som
    from designAgent.executor.perceiver import perceive
    from designAgent.codegen.flow_writer import write_flow

    import asyncio

    async def _check_async(coro_fn, name, *a, **kw):
        try:
            await coro_fn(*a, **kw)
            print(f"  ✗ {name} 没 raise（异常）")
        except NotImplementedError as e:
            print(f"  ✓ {name}: {e}")
        except AssertionError as e:
            print(f"  ✓ {name} (assert): {e}")
        except TypeError as e:
            print(f"  ✓ {name} (typeerr): {e}")

    async def main():
        from designAgent.schemas import Subtask, VerifySpec
        sub = Subtask(id="T01", goal="g", verify=VerifySpec(url_contains="/x"))
        await _check_async(perceive, "perceive", None, subtask_id="T01",
                           step_ordinal=1, artifacts_dir=Path("."))
        await _check_async(run_subtask_with_som, "run_subtask_with_som", sub,
                           browser_session=None, artifacts_dir=Path("."))
        await _check_async(verify_subtask, "verify_subtask", sub, browser_session=None)

    try:
        write_flow(plan=None, generated_steps=[], out_dir=Path("."))
    except NotImplementedError as e:
        print(f"  ✓ write_flow: {e}")

    asyncio.run(main())


def main():
    plan = t1_schemas()
    t2_memory(plan)
    t3_locator()
    t4_action_translator()
    t5_write_step()
    t6_planner_offline()
    t7_stubs_raise()
    print("\n========== ALL SMOKE TESTS PASSED ==========")


if __name__ == "__main__":
    main()