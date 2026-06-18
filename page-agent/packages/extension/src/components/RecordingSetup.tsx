import { CornerUpLeft, Send } from 'lucide-react'
import { useEffect, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import {
	DEFAULT_LEARNING_FORM,
	type LearningTaskForm,
	type LoginState,
	serializeToMarkdown,
	validateForm,
} from '@/lib/recording-task'

const STORAGE_KEY = 'recordingTaskForm'

interface RecordingSetupProps {
	onSubmit: (markdown: string) => void
	onCancel?: () => void
	headerExtras?: React.ReactNode
}

const LOGIN_OPTIONS: { value: LoginState; label: string }[] = [
	{ value: 'logged_in', label: '我已登录' },
	{ value: 'i_will_login', label: '我会代登' },
	{ value: 'agent_login', label: '你自己登' },
]

export function RecordingSetup({ onSubmit, onCancel, headerExtras }: RecordingSetupProps) {
	const [form, setForm] = useState<LearningTaskForm>(DEFAULT_LEARNING_FORM)
	const [loaded, setLoaded] = useState(false)
	const [previewOpen, setPreviewOpen] = useState(false)
	const [error, setError] = useState<string | null>(null)

	useEffect(() => {
		chrome.storage.local.get(STORAGE_KEY).then((result) => {
			const saved = result[STORAGE_KEY] as Partial<LearningTaskForm> | undefined
			if (saved) {
				// Merge with defaults so older saved forms (with deleted fields)
				// don't blow up — extra fields are simply ignored on read.
				setForm({ ...DEFAULT_LEARNING_FORM, ...saved })
			}
			setLoaded(true)
		})
	}, [])

	useEffect(() => {
		if (!loaded) return
		const t = setTimeout(() => {
			chrome.storage.local.set({ [STORAGE_KEY]: form })
		}, 300)
		return () => clearTimeout(t)
	}, [form, loaded])

	const update = <K extends keyof LearningTaskForm>(key: K, value: LearningTaskForm[K]) => {
		setForm((prev) => ({ ...prev, [key]: value }))
	}

	const handleSubmit = () => {
		const err = validateForm(form)
		if (err) {
			setError(err)
			return
		}
		setError(null)
		onSubmit(serializeToMarkdown(form))
	}

	const markdownPreview = serializeToMarkdown(form)

	return (
		<div className="flex flex-col h-screen bg-background">
			<header className="flex items-center justify-between border-b px-3 py-2">
				<div className="flex items-center gap-2">
					<span className="text-sm font-medium">🧠 智能学习配置</span>
				</div>
				<div className="flex items-center gap-1">
					{headerExtras}
					{onCancel && (
						<Button
							variant="ghost"
							size="icon-sm"
							onClick={onCancel}
							aria-label="Back"
							className="cursor-pointer"
							title="退出智能学习模式"
						>
							<CornerUpLeft className="size-3.5" />
						</Button>
					)}
				</div>
			</header>

			<div className="flex-1 overflow-y-auto p-3 space-y-4">
				<div className="rounded-md border-l-2 border-primary bg-primary/5 px-3 py-2 text-[11px] text-muted-foreground">
					Agent 将自主探索这个业务系统，识别可复用的业务工具并生成长期可用的工具集。
					遇到不确定时它会主动询问你的意见。
				</div>
				<SystemSection form={form} update={update} />
				<GoalSection form={form} update={update} />
				<WorkflowSection form={form} update={update} />
				<SafetySection form={form} update={update} />
				<CompletionSection form={form} update={update} />

				<details
					className="rounded-md border bg-muted/30 p-2"
					open={previewOpen}
					onToggle={(e) => setPreviewOpen((e.target as HTMLDetailsElement).open)}
				>
					<summary className="text-xs text-muted-foreground cursor-pointer select-none">
						预览：将发送给 agent 的指令
					</summary>
					<pre className="mt-2 text-[10px] font-mono whitespace-pre-wrap break-all text-muted-foreground max-h-60 overflow-auto">
						{markdownPreview}
					</pre>
				</details>
			</div>

			<footer className="border-t p-3 flex flex-col gap-2">
				{error && (
					<div className="text-[11px] text-destructive bg-destructive/10 px-2 py-1 rounded">
						{error}
					</div>
				)}
				<Button onClick={handleSubmit} className="w-full h-9 text-xs cursor-pointer">
					<Send className="size-3" />
					启动智能学习
				</Button>
			</footer>
		</div>
	)
}

// ---------- Section: 系统 ----------

function SystemSection({
	form,
	update,
}: {
	form: LearningTaskForm
	update: <K extends keyof LearningTaskForm>(key: K, value: LearningTaskForm[K]) => void
}) {
	const set = (patch: Partial<LearningTaskForm['system']>) =>
		update('system', { ...form.system, ...patch })
	return (
		<Section title="系统" hint="告诉 agent 当前在哪个网站、是否已登录">
			<Field label="平台名称">
				<Input
					placeholder="如：京东外呼坐席工作台"
					value={form.system.name}
					onChange={(e) => set({ name: e.target.value })}
					className="text-xs h-8"
				/>
			</Field>
			<Field label="入口 URL">
				<Input
					placeholder="https://..."
					value={form.system.entryUrl}
					onChange={(e) => set({ entryUrl: e.target.value })}
					className="text-xs h-8"
				/>
			</Field>
			<Field label="登录状态">
				<div className="flex gap-1">
					{LOGIN_OPTIONS.map((opt) => (
						<Button
							key={opt.value}
							type="button"
							variant={form.system.loginState === opt.value ? 'default' : 'outline'}
							size="sm"
							onClick={() => set({ loginState: opt.value })}
							className="flex-1 h-8 text-xs cursor-pointer"
						>
							{opt.label}
						</Button>
					))}
				</div>
			</Field>
		</Section>
	)
}

// ---------- Section: 学习目标 ----------

function GoalSection({
	form,
	update,
}: {
	form: LearningTaskForm
	update: <K extends keyof LearningTaskForm>(key: K, value: LearningTaskForm[K]) => void
}) {
	const set = (patch: Partial<LearningTaskForm['goal']>) =>
		update('goal', { ...form.goal, ...patch })

	return (
		<Section
			title="学习目标"
			hint="一句话描述本次要覆盖的业务范围。Agent 会自主识别可复用的业务工具"
		>
			<Field label="学习范围">
				<Textarea
					placeholder="如：覆盖坐席从'置忙'到'话后保存'的完整闭环"
					value={form.goal.summary}
					onChange={(e) => set({ summary: e.target.value })}
					rows={2}
					className="text-xs"
				/>
			</Field>
		</Section>
	)
}

// ---------- Section: 流程 ----------

function WorkflowSection({
	form,
	update,
}: {
	form: LearningTaskForm
	update: <K extends keyof LearningTaskForm>(key: K, value: LearningTaskForm[K]) => void
}) {
	const set = (patch: Partial<LearningTaskForm['workflow']>) =>
		update('workflow', { ...form.workflow, ...patch })
	return (
		<Section title="流程" hint="按顺序写出步骤；每行一步">
			<Field label="主流程步骤">
				<Textarea
					placeholder={'1. 等待坐席状态变成"置忙"\n2. 点击"客户详情"区域\n3. ...'}
					value={form.workflow.steps}
					onChange={(e) => set({ steps: e.target.value })}
					rows={6}
					className="text-xs"
				/>
			</Field>
			<Field label="异常分支" hint="可选，描述何时触发与如何处理">
				<Textarea
					placeholder={'- 任务下拉没有 option：直接 done\n- 长时间无变化：ask_user'}
					value={form.workflow.exceptions}
					onChange={(e) => set({ exceptions: e.target.value })}
					rows={3}
					className="text-xs"
				/>
			</Field>
		</Section>
	)
}

// ---------- Section: 安全约束 ----------

function SafetySection({
	form,
	update,
}: {
	form: LearningTaskForm
	update: <K extends keyof LearningTaskForm>(key: K, value: LearningTaskForm[K]) => void
}) {
	const set = (patch: Partial<LearningTaskForm['safety']>) =>
		update('safety', { ...form.safety, ...patch })
	return (
		<Section title="安全约束" hint="强烈建议填，否则 agent 默认会真执行（可能污染数据）">
			<Field label="✅ 可以真执行">
				<Textarea
					placeholder={'- 点菜单、查看详情\n- 在表单写测试文字'}
					value={form.safety.canRealExecute}
					onChange={(e) => set({ canRealExecute: e.target.value })}
					rows={3}
					className="text-xs"
				/>
			</Field>
			<Field label="⚠️ 仅记录 locator，不要真执行">
				<Textarea
					placeholder={'- 拨号按钮（会真打电话！）\n- 保存按钮（会真提交）'}
					value={form.safety.recordOnly}
					onChange={(e) => set({ recordOnly: e.target.value })}
					rows={3}
					className="text-xs"
				/>
			</Field>
			<Field label="🧪 测试数据">
				<Textarea
					placeholder={'- 测试任务名：yang_test_03\n- 表单文字：录制测试'}
					value={form.safety.testData}
					onChange={(e) => set({ testData: e.target.value })}
					rows={2}
					className="text-xs"
				/>
			</Field>
		</Section>
	)
}

// ---------- Section: 完成标准 ----------

function CompletionSection({
	form,
	update,
}: {
	form: LearningTaskForm
	update: <K extends keyof LearningTaskForm>(key: K, value: LearningTaskForm[K]) => void
}) {
	const set = (patch: Partial<LearningTaskForm['completion']>) =>
		update('completion', { ...form.completion, ...patch })
	return (
		<Section title="完成标准" hint="什么时候应该结束录制">
			<Field label="完成条件">
				<Textarea
					placeholder="如：覆盖了上面流程的所有步骤后，调用 done"
					value={form.completion.condition}
					onChange={(e) => set({ condition: e.target.value })}
					rows={2}
					className="text-xs"
				/>
			</Field>
			<Field label="步数预算">
				<Input
					type="number"
					min={1}
					max={200}
					value={form.completion.stepBudget ?? ''}
					onChange={(e) => set({ stepBudget: e.target.value ? Number(e.target.value) : null })}
					className="text-xs h-8 [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none [-moz-appearance:textfield]"
				/>
			</Field>
		</Section>
	)
}

// ---------- Building blocks ----------

function Section({
	title,
	hint,
	children,
}: {
	title: string
	hint?: string
	children: React.ReactNode
}) {
	return (
		<section className="rounded-md border bg-card p-3 flex flex-col gap-2.5">
			<div>
				<h3 className="text-xs font-semibold">{title}</h3>
				{hint && <p className="text-[10px] text-muted-foreground mt-0.5">{hint}</p>}
			</div>
			{children}
		</section>
	)
}

function Field({
	label,
	hint,
	children,
}: {
	label: string
	hint?: string
	children: React.ReactNode
}) {
	return (
		<div className="flex flex-col gap-1">
			<div className="flex items-baseline gap-2">
				<label className="text-[11px] font-medium text-muted-foreground">{label}</label>
				{hint && <span className="text-[10px] text-muted-foreground/70">{hint}</span>}
			</div>
			{children}
		</div>
	)
}
