"""
designAgent.memory.store · FlowState 落盘/读回
================================================

对应 DESIGN.md §4.5。

设计约定：
  - state.json 是「本次 flow 的真相来源」。每次 subtask 状态变化都要 save_state。
  - 进程崩溃重启 → load_state 恢复，不需要重跑已 passed 的 subtask。
  - plan.json 不可变（planner 产出后只读）；状态的变化只写 state.json。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..schemas import FlowState, Plan


def state_path_for(artifacts_dir: Path) -> Path:
    return artifacts_dir / "state.json"


def plan_path_for(artifacts_dir: Path) -> Path:
    return artifacts_dir / "plan.json"


def save_plan(plan: Plan, artifacts_dir: Path) -> Path:
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    p = plan_path_for(artifacts_dir)
    p.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    return p


def save_state(state: FlowState) -> Path:
    state.updated_at = datetime.utcnow()
    artifacts_dir = state.plan_path.parent
    p = state_path_for(artifacts_dir)
    p.write_text(state.model_dump_json(indent=2), encoding="utf-8")
    return p


def load_state(artifacts_dir: Path) -> FlowState | None:
    p = state_path_for(artifacts_dir)
    if not p.exists():
        return None
    return FlowState.model_validate_json(p.read_text(encoding="utf-8"))


def load_plan(artifacts_dir: Path) -> Plan:
    p = plan_path_for(artifacts_dir)
    return Plan.model_validate_json(p.read_text(encoding="utf-8"))