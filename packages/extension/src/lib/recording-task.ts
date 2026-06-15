/**
 * Structured task form for the autonomous-learning sidepanel.
 *
 * Mirrors the simplified template documented at
 * `docs/recording-task-template.md`. The serializer produces the same
 * markdown shape, so the explorer agent receives a familiar prompt while
 * the user fills a structured form instead of free-form text.
 *
 * Macro discovery is now agent-driven: the user describes the *scope* of
 * what to learn in `goal.summary`, and the agent decides which sequences
 * of interactions to wrap as reusable macros. The agent is also explicitly
 * encouraged to lean on the supervisor via ask_user.
 */

export type LoginState = 'logged_in' | 'i_will_login' | 'agent_login'

export interface LearningTaskForm {
	system: {
		name: string
		entryUrl: string
		loginState: LoginState
	}
	goal: {
		summary: string
	}
	workflow: {
		steps: string
		exceptions: string
	}
	safety: {
		canRealExecute: string
		recordOnly: string
		testData: string
	}
	completion: {
		condition: string
		stepBudget: number | null
	}
}

/** @deprecated Kept as an alias so older imports keep compiling. */
export type RecordingTaskForm = LearningTaskForm

export const DEFAULT_LEARNING_FORM: LearningTaskForm = {
	system: {
		name: '',
		entryUrl: '',
		loginState: 'logged_in',
	},
	goal: {
		summary: '',
	},
	workflow: {
		steps: '',
		exceptions: '',
	},
	safety: {
		canRealExecute: '',
		recordOnly: '',
		testData: '',
	},
	completion: {
		condition: '',
		stepBudget: 30,
	},
}

/** @deprecated Use DEFAULT_LEARNING_FORM. Alias kept for compat. */
export const DEFAULT_RECORDING_FORM = DEFAULT_LEARNING_FORM

const LOGIN_LABEL: Record<LoginState, string> = {
	logged_in: '我已登录，直接进入工作台',
	i_will_login: '我会代登，由我自己完成登录',
	agent_login: '你自己登录',
}

/**
 * Serialize the form into the markdown the explorer agent expects.
 * The output mirrors `docs/recording-task-template.md` so the agent
 * sees a familiar structure regardless of whether the user filled the
 * form or pasted markdown directly.
 */
export function serializeToMarkdown(form: LearningTaskForm): string {
	const lines: string[] = []

	lines.push('## 系统')
	lines.push(`- 名称：${form.system.name || '<未填>'}`)
	lines.push(`- 入口 URL：${form.system.entryUrl || '<未填>'}`)
	lines.push(`- 你需要先做：${LOGIN_LABEL[form.system.loginState]}`)
	lines.push('')

	lines.push('## 学习目标')
	if (form.goal.summary.trim()) {
		lines.push(form.goal.summary.trim())
	} else {
		lines.push('<请描述本次要覆盖的业务范围>')
	}
	lines.push('')
	lines.push(
		'由你自主判断哪些操作序列值得沉淀为可复用的 macro（业务语义单元），并用 begin_macro / end_macro 包起来。遇到任何不确定、有风险或被卡住的情况，主动调用 ask_user 寻求我的帮助。'
	)
	lines.push('')

	lines.push('## 流程')
	if (form.workflow.steps.trim()) {
		lines.push('按顺序执行：')
		lines.push(form.workflow.steps.trim())
		lines.push('')
	}
	if (form.workflow.exceptions.trim()) {
		lines.push('异常分支：')
		lines.push(form.workflow.exceptions.trim())
		lines.push('')
	}

	const hasSafety =
		form.safety.canRealExecute.trim() ||
		form.safety.recordOnly.trim() ||
		form.safety.testData.trim()
	if (hasSafety) {
		lines.push('## 安全约束')
		if (form.safety.canRealExecute.trim()) {
			lines.push('✅ 可以真执行：')
			lines.push(form.safety.canRealExecute.trim())
			lines.push('')
		}
		if (form.safety.recordOnly.trim()) {
			lines.push('⚠️ 仅记录 locator，不要真执行：')
			lines.push(form.safety.recordOnly.trim())
			lines.push('遇到这类动作：annotate_atom 后调用 ask_user 让我确认。')
			lines.push('')
		}
		if (form.safety.testData.trim()) {
			lines.push('🧪 测试数据：')
			lines.push(form.safety.testData.trim())
			lines.push('')
		}
	}

	lines.push('## 完成标准')
	if (form.completion.condition.trim()) {
		lines.push(form.completion.condition.trim())
	} else {
		lines.push('当你认为已经覆盖了上面的学习目标时，调用 done 工具结束。')
	}
	if (form.completion.stepBudget && form.completion.stepBudget > 0) {
		lines.push(`步数预算：${form.completion.stepBudget} 步。超出请提前 done 并报告进度。`)
	}

	return lines.join('\n').trim()
}

/** Lightweight validation — returns the first blocking error, if any. */
export function validateForm(form: LearningTaskForm): string | null {
	if (!form.system.name.trim()) return '请填写系统名称'
	if (!form.system.entryUrl.trim()) return '请填写入口 URL'
	if (!form.goal.summary.trim()) return '请填写学习目标'
	if (!form.workflow.steps.trim()) return '请填写流程步骤'
	return null
}
