"""
designAgent · Core Pydantic Contracts
======================================

所有跨模块传递的对象都用这里的模型，禁止裸 dict 飞来飞去。
对应 DESIGN.md §2。

设计原则：
  - 字段只放「真正跨模块消费」的数据；模块内部的中间量留在模块里。
  - 所有路径用 pathlib.Path；所有时间用 datetime（UTC）。
  - 新增字段时优先加默认值，保持向后兼容（v0.1 还没固化，破坏性改动可接受）。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

SubtaskStatus = Literal["pending", "running", "passed", "failed", "skipped"]
Confidence = Literal["high", "medium", "low"]


# ---------- Verify ----------


class VerifyHint(BaseModel):
    """子任务的"完成信号"。

    设计变更（v0.2）：不再做硬性结构化匹配（url_contains / visible_texts /
    element_present / custom_js）。验收完全交给 VLM —— 它会拿到子任务 goal、
    preconditions、本字段（自然语言描述）以及当前页面截图+DOM 摘要，自己裁决。

    `success_signal` 可空：planner 实在描述不出来时也可以省略，VLM 会回退到
    仅根据 goal 判断。
    """

    success_signal: str | None = Field(
        default=None,
        description="自然语言描述\"页面长成什么样就算这个 subtask 完成了\"，"
        "如：\"已离开登录页，右上角出现用户头像或邮箱\"。"
        "禁止写 selector/xpath/JS 代码，纯描述视觉与语义。",
    )


# ---------- Plan / Subtask ----------


class Subtask(BaseModel):
    id: str  # T01, T02, ...
    goal: str
    preconditions: list[str] = Field(default_factory=list)
    verify: VerifyHint = Field(default_factory=VerifyHint)
    max_steps: int = 25
    retries: int = 2
    status: SubtaskStatus = "pending"
    max_actions_per_step: int | None = Field(
        default=None,
        description="每步最多几个 action。None 表示使用全局默认值（当前为 1）；"
        "验证码等需要同一步多 action 的 subtask 可设为 5。",
    )

    # 运行期填充
    final_url: str | None = None
    failure_reason: str | None = None
    codegen_passed: bool = False  # codegen 固化+沙箱回放+裁判全部通过


class Plan(BaseModel):
    flow_id: str
    user_prompt: str
    start_url: str | None = None
    subtasks: list[Subtask]
    created_at: datetime = Field(default_factory=datetime.utcnow)


# ---------- Execution ----------


class StepRecord(BaseModel):
    """一次 browser-use Agent step 的精简记录（codegen 读它决议 locator）。"""

    step_index: int
    action_name: str  # e.g. "click_element_by_index", "input_text"
    action_args: dict = Field(default_factory=dict)
    selected_element_index: int | None = None
    selector_map_snapshot_path: Path | None = None  # 对应 perceiver 采到的那一帧
    screenshot_path: Path | None = None
    screenshot_som_path: Path | None = None
    llm_thought: str | None = None
    error: str | None = None


class ExecutionResult(BaseModel):
    subtask_id: str
    status: Literal["passed", "failed"]
    steps: list[StepRecord] = Field(default_factory=list)
    final_url: str = ""
    failure_reason: str | None = None

    # 到达 verify 通过那一步的截止索引（codegen 用它截尾，丢掉回头路）
    effective_step_cutoff: int | None = None


# ---------- Evidence (for LLM-driven codegen) ----------


class ActionEvidence(BaseModel):
    """一个 action 的完整证据 —— 给合成 LLM 写 Playwright 用。

    保留 browser-use 已经替我们记好的所有素材：
    - args（含 <secret>xxx</secret> 占位符，便于合成期识别）
    - interacted_element：DOMInteractedElement 序列化字典
        含 ax_name / x_path / attributes / bounds(x,y,w,h) / stable_hash / node_name
    - is_secret：args.text 含 <secret> 占位符
    - extracted_content：action 执行后从页面提取的文本（如"当前任务无可拨打客户"）
    - long_term_memory：Agent 在该步的长期记忆（含关键判断结论）
    """

    name: str
    args: dict = Field(default_factory=dict)
    interacted_element: dict | None = None
    is_secret: bool = False
    error: str | None = None
    extracted_content: str | None = None
    long_term_memory: str | None = None


class StepEvidence(BaseModel):
    """一个 browser-use Agent step 的完整证据。

    一个 step 内可能有 1~N 个 action（browser-use LLM 一次可输出多个 ▶️）。
    截图 / DOM 摘要 / outerHTML 都按"该 step 的第一个 action 之前"的状态采。
    """

    step_index: int
    actions: list[ActionEvidence] = Field(default_factory=list)
    pre_screenshot_path: Path | None = None
    pre_screenshot_som_path: Path | None = None
    pre_dom_summary_path: Path | None = None  # llm_dom.txt（简化文本）
    pre_outer_html_path: Path | None = None
    selector_map_path: Path | None = None
    state_url_before: str = ""
    state_title_before: str = ""
    state_url_after: str = ""
    state_title_after: str = ""
    llm_thought: str | None = None  # next_goal / thinking
    llm_eval: str | None = None  # 上一步评估文本
    page_feedback: str | None = None  # v0.2: 页面通知/提示/空状态文本


class SubtaskEvidence(BaseModel):
    """一个 subtask 的全部证据 —— 落盘 evidence.json，是合成 LLM 的唯一输入。"""

    subtask_id: str
    goal: str
    preconditions: list[str] = Field(default_factory=list)
    success_signal: str | None = None
    start_url: str | None = None
    final_url: str = ""
    sensitive_keys: list[str] = Field(default_factory=list)
    steps: list[StepEvidence] = Field(default_factory=list)


# ---------- Replay / Judge ----------


class ReplayReport(BaseModel):
    """沙箱回放一段固化脚本的结果。"""

    subtask_id: str
    iteration: int  # 第几次合成尝试，从 1 开始
    step_file: Path
    run_succeeded: bool  # 脚本本身有没有抛异常
    traceback: str | None = None
    final_url: str = ""
    final_title: str = ""
    final_screenshot_path: Path | None = None
    storage_state_path: Path | None = None  # 跑完之后 dump 的，给下一个 subtask 用
    duration_seconds: float = 0.0


class JudgeVerdict(BaseModel):
    """VLM 看回放结果给出的判决。"""

    passed: bool
    reason: str = ""


# ---------- Codegen ----------


class LocatorDecision(BaseModel):
    """把 SoM 索引决议为 Playwright locator 的结果，一条动作一条。"""

    step_index: int
    element_index_in_som: int
    chosen_locator: str = Field(
        ...,
        description="完整 Playwright 表达式，例：page.get_by_role('button', name='登录')",
    )
    fallback_xpath: str | None = None
    confidence: Confidence = "medium"
    reasoning: str = ""

    # 便于 codegen 注释生成的语义提示（来自 AX name / visible text / placeholder）
    semantic_label: str | None = None


class GeneratedStep(BaseModel):
    """一条 codegen 后的 Playwright step 文件的元信息。"""

    subtask_id: str
    ordinal: int  # 01, 02, ...
    file_path: Path  # steps/NN_xxx.py
    locator_decisions: list[LocatorDecision] = Field(default_factory=list)


class FlowArtifact(BaseModel):
    """一次完整 flow 的最终产物清单。"""

    flow_id: str
    plan_path: Path
    state_path: Path
    main_py_path: Path
    steps: list[GeneratedStep] = Field(default_factory=list)
    passed: bool = False
    finished_at: datetime | None = None


# ---------- Memory / State ----------


class FlowState(BaseModel):
    """artifacts/<flow_id>/state.json 的形态。"""

    flow_id: str
    plan_path: Path
    subtasks: list[Subtask]
    last_known_url: str | None = None
    updated_at: datetime = Field(default_factory=datetime.utcnow)


# ---------- Config (YAML) ----------


class CredentialsRef(BaseModel):
    """凭据从环境变量动态注入，不直接落配置。"""

    username_env: str | None = None
    password_env: str | None = None
    # 预留字段：以后可能要把短信验证码 / OTP / cookie 也接进来
    extra_env: dict[str, str] = Field(
        default_factory=dict,
        description="key=逻辑名（如 sms_code），value=env 变量名",
    )


class FlowConstraints(BaseModel):
    max_steps_per_subtask: int = 30
    headless: bool = False
    # 跑失败时是否仍然把已通过的 subtask 固化成代码
    keep_partial_codegen: bool = True


class FlowConfig(BaseModel):
    """YAML 配置文件的契约。

    最小可用集：flow_id + start_url + goal。
    其余字段都有合理默认值。
    """

    flow_id: str
    start_url: str | None = None
    goal: str = Field(..., description="自然语言描述的总需求，会喂给 planner")
    credentials: CredentialsRef = Field(default_factory=CredentialsRef)
    tools: list[str] = Field(
        default_factory=list,
        description="启用的工具名，如 captcha_solver",
    )
    constraints: FlowConstraints = Field(default_factory=FlowConstraints)

    # 配置文件路径本身，方便日志（运行时填）
    source_path: Path | None = None