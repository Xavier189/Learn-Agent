import { CornerUpLeft, Plus, Send, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import {
	DEFAULT_RECORDING_FORM,
	type LoginState,
	type RecordingTaskForm,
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
	const [form, setForm] = useState<RecordingTaskForm>(DEFAULT_RECORDING_FORM)
	const [loaded, setLoaded] = useState(false)
	const [previewOpen, setPreviewOpen] = useState(false)
	const [error, setError] = useState<string | null>(null)

	useEffect(() => {
		chrome.storage.local.get(STORAGE_KEY).then((result) => {
			const saved = result[STORAGE_KEY] as RecordingTaskForm | undefined
			if (saved) {
				setForm({ ...DEFAULT_RECORDING_FORM, ...saved })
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

	const update = <K extends keyof RecordingTaskForm>(key: K, value: RecordingTaskForm[K]) => {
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
					<span className="text-sm font-medium">📋 录制任务表单</span>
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
							title="退出 Explorer 模式"
						>
							<CornerUpLeft className="size-3.5" />
						</Button>
					)}
				</div>
			</header>

			<div className="flex-1 overflow-y-auto p-3 space-y-4">
				<SystemSection form={form} update={update} />
				<GoalSection form={form} update={update} />
				<WorkflowSection form={form} update={update} />
				<KnownElementsSection form={form} update={update} />
				<StatesSection form={form} update={update} />
				<SafetySection form={form} update={update} />
				<CompletionSection form={form} update={update} />

				<details
					className="rounded-md border bg-muted/30 p-2"
					open={previewOpen}
					onToggle={(e) => setPreviewOpen((e.target as HTMLDetailsElement).open)}
				>
					<summary className="text-xs text-muted-foreground cursor-pointer select-none">
						预览生成的 markdown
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
					开始录制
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
	form: RecordingTaskForm
	update: <K extends keyof RecordingTaskForm>(key: K, value: RecordingTaskForm[K]) => void
}) {
	const set = (patch: Partial<RecordingTaskForm['system']>) =>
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

// ---------- Section: 录制目标 ----------

function GoalSection({
	form,
	update,
}: {
	form: RecordingTaskForm
	update: <K extends keyof RecordingTaskForm>(key: K, value: RecordingTaskForm[K]) => void
}) {
	const set = (patch: Partial<RecordingTaskForm['goal']>) =>
		update('goal', { ...form.goal, ...patch })

	const updateMacro = (idx: number, patch: Partial<{ name: string; description: string }>) => {
		const next = form.goal.macros.slice()
		next[idx] = { ...next[idx], ...patch }
		set({ macros: next })
	}
	const addMacro = () => set({ macros: [...form.goal.macros, { name: '', description: '' }] })
	const removeMacro = (idx: number) => set({ macros: form.goal.macros.filter((_, i) => i !== idx) })

	return (
		<Section title="录制目标" hint="本次要覆盖的业务范围 + 期望产出的 macro 列表">
			<Field label="一句话描述">
				<Textarea
					placeholder="如：覆盖坐席从'置忙'到'话后保存'的完整闭环"
					value={form.goal.summary}
					onChange={(e) => set({ summary: e.target.value })}
					rows={2}
					className="text-xs"
				/>
			</Field>
			<Field label="期望产出的 macro" hint="snake_case 命名 + 一句话用途。留空则由 agent 自主拆分">
				<div className="flex flex-col gap-2">
					{form.goal.macros.map((m, idx) => (
						<div key={idx} className="flex gap-1.5 items-start">
							<Input
								placeholder="macro_name"
								value={m.name}
								onChange={(e) => updateMacro(idx, { name: e.target.value })}
								className="text-xs h-8 flex-1 font-mono"
							/>
							<Input
								placeholder="一句话描述"
								value={m.description}
								onChange={(e) => updateMacro(idx, { description: e.target.value })}
								className="text-xs h-8 flex-[2]"
							/>
							<Button
								type="button"
								variant="ghost"
								size="icon-sm"
								onClick={() => removeMacro(idx)}
								aria-label="Remove macro"
								className="cursor-pointer shrink-0"
							>
								<Trash2 className="size-3" />
							</Button>
						</div>
					))}
					<Button
						type="button"
						variant="outline"
						size="sm"
						onClick={addMacro}
						className="h-7 text-xs cursor-pointer"
					>
						<Plus className="size-3" />
						添加 macro
					</Button>
				</div>
			</Field>
		</Section>
	)
}

// ---------- Section: 流程 ----------

function WorkflowSection({
	form,
	update,
}: {
	form: RecordingTaskForm
	update: <K extends keyof RecordingTaskForm>(key: K, value: RecordingTaskForm[K]) => void
}) {
	const set = (patch: Partial<RecordingTaskForm['workflow']>) =>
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
					placeholder={
						'- 任务下拉没有 option：snapshot_state("no_more_tasks") 后 done\n- 长时间无变化：ask_user'
					}
					value={form.workflow.exceptions}
					onChange={(e) => set({ exceptions: e.target.value })}
					rows={3}
					className="text-xs"
				/>
			</Field>
		</Section>
	)
}

// ---------- Section: 已验证的页面元素 ----------

function KnownElementsSection({
	form,
	update,
}: {
	form: RecordingTaskForm
	update: <K extends keyof RecordingTaskForm>(key: K, value: RecordingTaskForm[K]) => void
}) {
	const updateItem = (idx: number, patch: Partial<{ name: string; locator: string }>) => {
		const next = form.knownElements.slice()
		next[idx] = { ...next[idx], ...patch }
		update('knownElements', next)
	}
	const addItem = () => update('knownElements', [...form.knownElements, { name: '', locator: '' }])
	const removeItem = (idx: number) =>
		update(
			'knownElements',
			form.knownElements.filter((_, i) => i !== idx)
		)

	return (
		<Section title="已验证的页面元素" hint="可选。给 agent 准确的 xpath / css / 文本锚点，省掉试错">
			<div className="flex flex-col gap-2">
				{form.knownElements.map((e, idx) => (
					<div key={idx} className="flex flex-col gap-1.5 border rounded-md p-2">
						<div className="flex gap-1.5 items-center">
							<Input
								placeholder="元素名（如：拨号按钮）"
								value={e.name}
								onChange={(ev) => updateItem(idx, { name: ev.target.value })}
								className="text-xs h-7 flex-1"
							/>
							<Button
								type="button"
								variant="ghost"
								size="icon-sm"
								onClick={() => removeItem(idx)}
								aria-label="Remove element"
								className="cursor-pointer shrink-0 size-7"
							>
								<Trash2 className="size-3" />
							</Button>
						</div>
						<Textarea
							placeholder="xpath / css / 文本锚点"
							value={e.locator}
							onChange={(ev) => updateItem(idx, { locator: ev.target.value })}
							rows={2}
							className="text-[11px] font-mono"
						/>
					</div>
				))}
				<Button
					type="button"
					variant="outline"
					size="sm"
					onClick={addItem}
					className="h-7 text-xs cursor-pointer"
				>
					<Plus className="size-3" />
					添加元素
				</Button>
			</div>
		</Section>
	)
}

// ---------- Section: 业务状态 ----------

function StatesSection({
	form,
	update,
}: {
	form: RecordingTaskForm
	update: <K extends keyof RecordingTaskForm>(key: K, value: RecordingTaskForm[K]) => void
}) {
	const set = (patch: Partial<RecordingTaskForm['states']>) =>
		update('states', { ...form.states, ...patch })
	return (
		<Section title="业务状态" hint="可选。snake_case 状态名 + 变迁路径">
			<Field label="状态列表" hint="逗号或空格分隔">
				<Textarea
					placeholder="offline, busy, detail_loaded, dial_ready, postcall"
					value={form.states.list}
					onChange={(e) => set({ list: e.target.value })}
					rows={2}
					className="text-xs font-mono"
				/>
			</Field>
			<Field label="状态变迁路径">
				<Input
					placeholder="offline → busy → detail_loaded → dial_ready → postcall"
					value={form.states.transitions}
					onChange={(e) => set({ transitions: e.target.value })}
					className="text-xs h-8 font-mono"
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
	form: RecordingTaskForm
	update: <K extends keyof RecordingTaskForm>(key: K, value: RecordingTaskForm[K]) => void
}) {
	const set = (patch: Partial<RecordingTaskForm['safety']>) =>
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
			<Field label="⚠️ 仅录制 locator，不要真执行">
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
	form: RecordingTaskForm
	update: <K extends keyof RecordingTaskForm>(key: K, value: RecordingTaskForm[K]) => void
}) {
	const set = (patch: Partial<RecordingTaskForm['completion']>) =>
		update('completion', { ...form.completion, ...patch })
	return (
		<Section title="完成标准" hint="什么时候应该结束录制">
			<Field label="完成条件">
				<Textarea
					placeholder="如：当上面 4 个 macro 都已 begin/end 后，调用 done"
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
