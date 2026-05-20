/**
 * Structured recording-task form for the Explorer sidepanel.
 *
 * Mirrors the 7-section template documented at
 * `docs/recording-task-template.md`. The serializer produces the same
 * markdown shape, so the explorer agent receives a familiar prompt while
 * the user fills a structured form instead of free-form text.
 */

export type LoginState = 'logged_in' | 'i_will_login' | 'agent_login'

export interface MacroSpec {
	/** snake_case macro name */
	name: string
	/** one-line description */
	description: string
}

export interface KnownElement {
	/** human-readable name, e.g. "拨号按钮" */
	name: string
	/** xpath / css / anchor text */
	locator: string
}

export interface RecordingTaskForm {
	system: {
		name: string
		entryUrl: string
		loginState: LoginState
	}
	goal: {
		summary: string
		macros: MacroSpec[]
	}
	workflow: {
		steps: string
		exceptions: string
	}
	knownElements: KnownElement[]
	states: {
		list: string
		transitions: string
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

export const DEFAULT_RECORDING_FORM: RecordingTaskForm = {
	system: {
		name: '',
		entryUrl: '',
		loginState: 'logged_in',
	},
	goal: {
		summary: '',
		macros: [{ name: '', description: '' }],
	},
	workflow: {
		steps: '',
		exceptions: '',
	},
	knownElements: [],
	states: {
		list: '',
		transitions: '',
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

const LOGIN_LABEL: Record<LoginState, string> = {
	logged_in: '我已登录，直接进入工作台',
	i_will_login: '我会代登，由我自己完成登录',
	agent_login: '你自己登录',
}

/**
 * Serialize the form into the markdown the Explorer agent expects.
 * The output mirrors `docs/recording-task-template.md` so the agent
 * sees a familiar structure regardless of whether the user filled the
 * form or pasted markdown directly.
 */
export function serializeToMarkdown(form: RecordingTaskForm): string {
	const lines: string[] = []

	lines.push('## 系统')
	lines.push(`- 名称：${form.system.name || '<未填>'}`)
	lines.push(`- 入口 URL：${form.system.entryUrl || '<未填>'}`)
	lines.push(`- 你需要先做：${LOGIN_LABEL[form.system.loginState]}`)
	lines.push('')

	lines.push('## 录制目标')
	if (form.goal.summary.trim()) {
		lines.push(form.goal.summary.trim())
		lines.push('')
	}
	const macros = form.goal.macros.filter((m) => m.name.trim() || m.description.trim())
	if (macros.length > 0) {
		lines.push('期望产出的 macro：')
		for (const m of macros) {
			const name = m.name.trim() || '<未命名>'
			const desc = m.description.trim() || '<未填描述>'
			lines.push(`- ${name}: ${desc}`)
		}
		lines.push('')
	}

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

	const knownElements = form.knownElements.filter((e) => e.name.trim() || e.locator.trim())
	if (knownElements.length > 0) {
		lines.push('## 已验证的页面元素')
		for (const e of knownElements) {
			const name = e.name.trim() || '<未命名>'
			const locator = e.locator.trim() || '<未填>'
			lines.push(`- ${name}：\`${locator}\``)
		}
		lines.push('')
	}

	if (form.states.list.trim() || form.states.transitions.trim()) {
		lines.push('## 业务状态')
		if (form.states.list.trim()) {
			lines.push('使用 snake_case，按变迁顺序：')
			const states = form.states.list
				.split(/[,，\s]+/)
				.map((s) => s.trim())
				.filter(Boolean)
			for (const s of states) {
				lines.push(`- ${s}`)
			}
		}
		if (form.states.transitions.trim()) {
			lines.push('')
			lines.push(`变迁主路径：${form.states.transitions.trim()}`)
		}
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
			lines.push('⚠️ 仅录制 locator，不要真执行：')
			lines.push(form.safety.recordOnly.trim())
			lines.push('遇到这类动作：annotate_atom + snapshot_state 后调用 ask_user 让我确认。')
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
		lines.push('当所有期望的 macro 都已 begin/end 后，调用 done 工具结束录制。')
	}
	if (form.completion.stepBudget && form.completion.stepBudget > 0) {
		lines.push(`步数预算：${form.completion.stepBudget} 步。超出请提前 done 并报告进度。`)
	}

	return lines.join('\n').trim()
}

/** Lightweight validation — returns the first blocking error, if any. */
export function validateForm(form: RecordingTaskForm): string | null {
	if (!form.system.name.trim()) return '请填写系统名称'
	if (!form.system.entryUrl.trim()) return '请填写入口 URL'
	if (!form.workflow.steps.trim()) return '请填写流程步骤'
	return null
}
