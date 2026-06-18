import { History, Library, Search, Send, Settings, Square } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'

import { AgentStuckCard } from '@/components/AgentStuckCard'
import { AskUserModal } from '@/components/AskUserModal'
import { ComposeSkillDrawer, type ComposeState } from '@/components/ComposeSkillDrawer'
import { ConfigPanel } from '@/components/ConfigPanel'
import { HistoryDetail } from '@/components/HistoryDetail'
import { HistoryList } from '@/components/HistoryList'
import { MacroCrystal } from '@/components/MacroCrystal'
import { RecordingSetup } from '@/components/RecordingSetup'
import { SkillsLoader } from '@/components/SkillsLoader'
import { TabsTimeline } from '@/components/TabsTimeline'
import { ActivityCard, EventCard } from '@/components/cards'
import { EmptyState, Logo, MotionOverlay, StatusDot } from '@/components/misc'
import { Button } from '@/components/ui/button'
import {
	InputGroup,
	InputGroupAddon,
	InputGroupButton,
	InputGroupTextarea,
} from '@/components/ui/input-group'
import { Toaster } from '@/components/ui/sonner'
import { saveSession } from '@/lib/db'
import { type PersonaOutput, personalizeError } from '@/lib/persona'

import { useAgent } from '../../agent/useAgent'

type View =
	| { name: 'chat' }
	| { name: 'config' }
	| { name: 'history' }
	| { name: 'history-detail'; sessionId: string }
	| { name: 'skills' }

// Tool-level errors come back wrapped with the leading "❌ " marker. Strip
// it before handing off to the persona module so its rules pattern-match
// the underlying message rather than the emoji.
function stripChecks(message: string): string {
	return message.replace(/^[❌✅]\s*/u, '').trim()
}

export default function App() {
	const [view, setView] = useState<View>({ name: 'chat' })
	const [inputValue, setInputValue] = useState('')
	const historyRef = useRef<HTMLDivElement>(null)
	const textareaRef = useRef<HTMLTextAreaElement>(null)

	const {
		status,
		history,
		activity,
		currentTask,
		config,
		mode,
		loadedSkills,
		skillsEnabled,
		pendingQuestion,
		tabs,
		currentTabId,
		execute,
		stop,
		configure,
		setMode,
		composeSkill,
		cancelCompose,
		loadSkillFromZip,
		unloadSkill,
		clearSkills,
		setSkillsEnabled,
		answerQuestion,
		announceMacroBoundary,
	} = useAgent()

	// Lightweight per-tab step counter. HistoricalEvent does not carry a
	// tabId today, so we accumulate by snapshotting `currentTabId` at the
	// time each new history entry arrives. Roughly correct: every agent
	// turn ends on a single tab. Roadmap: replace with explicit per-event
	// tabId once the core surfaces it.
	const [stepsByTab, setStepsByTab] = useState<Record<number, number>>({})
	const lastHistoryLenRef = useRef(0)
	useEffect(() => {
		const prev = lastHistoryLenRef.current
		const grown = history.length - prev
		lastHistoryLenRef.current = history.length
		if (grown > 0 && currentTabId != null) {
			setStepsByTab((prevCounts) => ({
				...prevCounts,
				[currentTabId]: (prevCounts[currentTabId] ?? 0) + grown,
			}))
		}
		// Reset when history is cleared (new task starts).
		if (grown < 0) {
			setStepsByTab({})
		}
	}, [history.length, currentTabId])

	// In-flight macro-deposit animations. Each crystal removes itself via
	// `onComplete`; multiple may overlap if the agent rapid-fires end_macro.
	const [crystals, setCrystals] = useState<{ id: string; name: string; stepCount: number }[]>([])

	// Listen for end_macro completion → trigger crystal + ribbon + toast.
	const lastMacroIdRef = useRef<string | null>(null)
	useEffect(() => {
		if (!activity || activity.type !== 'executed' || activity.tool !== 'end_macro') return

		const match = /Finished macro "([^"]+)" with (\d+) step/.exec(activity.output ?? '')
		if (!match) return

		const [, name, stepStr] = match
		const stepCount = Number.parseInt(stepStr, 10)
		// Activity events can fire repeatedly during a single tick (status
		// + history + activity all flush). Dedupe by a stable id derived
		// from the name + step count + activity input — same ack should
		// not retrigger the deposit ceremony.
		const dedupeKey = `${name}::${stepCount}::${JSON.stringify(activity.input)}`
		if (lastMacroIdRef.current === dedupeKey) return
		lastMacroIdRef.current = dedupeKey

		const id = `crystal_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`
		setCrystals((prev) => [...prev, { id, name, stepCount }])

		// Mask ribbon — fire-and-forget, errors logged inside useAgent.
		announceMacroBoundary(name, 'end')

		toast.success(`学到「${name}」`, {
			description: `${stepCount} 步`,
			icon: '✨',
		})
	}, [activity, announceMacroBoundary])

	const handleCrystalComplete = useCallback((id: string) => {
		setCrystals((prev) => prev.filter((c) => c.id !== id))
	}, [])

	// "Stuck" detection: only show the friendly card when the agent has
	// failed back-to-back. A single transient error gets the existing
	// ErrorCard treatment in the history list — escalating to a modal on
	// every blip would be way too noisy.
	const STUCK_THRESHOLD = 2
	const [stuckPersona, setStuckPersona] = useState<PersonaOutput | null>(null)
	const failureRunRef = useRef({ count: 0, lastTool: '' as string | undefined })
	useEffect(() => {
		if (!activity) return
		// Reset the failure run on any successful execution.
		if (activity.type === 'executed') {
			// `output` starts with '✅' on success and '❌' on tool-level error.
			if (!activity.output?.startsWith('❌')) {
				failureRunRef.current = { count: 0, lastTool: activity.tool }
				return
			}
			failureRunRef.current = {
				count: failureRunRef.current.count + 1,
				lastTool: activity.tool,
			}
			if (failureRunRef.current.count >= STUCK_THRESHOLD && !stuckPersona) {
				setStuckPersona(
					personalizeError(stripChecks(activity.output), {
						tool: activity.tool,
						input: activity.input,
					})
				)
			}
			return
		}
		if (activity.type === 'error') {
			failureRunRef.current = {
				count: failureRunRef.current.count + 1,
				lastTool: failureRunRef.current.lastTool,
			}
			if (failureRunRef.current.count >= STUCK_THRESHOLD && !stuckPersona) {
				setStuckPersona(
					personalizeError(activity.message, {
						tool: failureRunRef.current.lastTool,
					})
				)
			}
		}
	}, [activity, stuckPersona])

	// Reset on task lifecycle transitions so a stale stuck-card from one task
	// doesn't survive into the next.
	useEffect(() => {
		if (status === 'idle' || status === 'completed') {
			failureRunRef.current = { count: 0, lastTool: undefined }
			setStuckPersona(null)
		}
	}, [status])

	const handleStuckHelp = useCallback(
		(hint: string) => {
			setStuckPersona(null)
			failureRunRef.current.count = 0
			// If the agent already opened ask_user (rare race), feed the hint
			// through that channel so the suspended Promise resolves.
			// Otherwise we just toast the hint forward — the agent will see
			// the dismissal effect on its next retry.
			if (pendingQuestion) {
				pendingQuestion.resolve(hint)
				return
			}
			toast.info('提示已记录', { description: hint })
		},
		[pendingQuestion]
	)

	const handleStuckDismiss = useCallback((reason: 'retry' | 'skip') => {
		setStuckPersona(null)
		failureRunRef.current.count = 0
		toast.info(reason === 'retry' ? '让 agent 再试一次' : '已跳过')
	}, [])

	// Persist session when task finishes
	const prevStatusRef = useRef(status)
	useEffect(() => {
		const prev = prevStatusRef.current
		prevStatusRef.current = status

		if (
			prev === 'running' &&
			(status === 'completed' || status === 'error') &&
			history.length > 0 &&
			currentTask
		) {
			saveSession({ task: currentTask, history, status }).catch((err) =>
				console.error('[SidePanel] Failed to save session:', err)
			)
		}
	}, [status, history, currentTask])

	// Apply mode to <html> so every view (chat, config, recording-setup, …)
	// inherits the right --brand-accent token without each view threading
	// data-mode through its own root element.
	useEffect(() => {
		const root = document.documentElement
		root.setAttribute('data-mode', mode)
		return () => {
			root.removeAttribute('data-mode')
		}
	}, [mode])

	// Auto-scroll to bottom on new events
	useEffect(() => {
		if (historyRef.current) {
			historyRef.current.scrollTop = historyRef.current.scrollHeight
		}
	}, [history, activity])

	const runTask = useCallback(
		(task: string) => {
			const normalizedTask = task.trim()
			if (!normalizedTask || status === 'running') return

			setInputValue('')
			setView({ name: 'chat' })

			execute(normalizedTask).catch((error) => {
				console.error('[SidePanel] Failed to execute task:', error)
			})
		},
		[execute, status]
	)

	const handleSubmit = useCallback(
		(e?: React.SyntheticEvent) => {
			e?.preventDefault()
			runTask(inputValue)
		},
		[inputValue, runTask]
	)

	const handleStop = useCallback(() => {
		console.log('[SidePanel] Stopping task...')
		stop()
	}, [stop])

	const handleKeyDown = (e: React.KeyboardEvent) => {
		if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
			e.preventDefault()
			handleSubmit()
		}
	}

	const toggleExplorer = useCallback(() => {
		if (status === 'running') {
			console.warn('[SidePanel] Cannot switch mode while a task is running')
			return
		}
		setMode(mode === 'explorer' ? 'agent' : 'explorer')
	}, [mode, setMode, status])

	// Skill Author drawer state — lives in the sidepanel only (intentionally
	// not persisted; recomposing is cheap and a stale draft would confuse).
	const [composeState, setComposeState] = useState<ComposeState>({ phase: 'idle' })

	const handleComposeSkill = useCallback(async () => {
		const modelHint =
			config?.authorLlm?.useMainModel === false
				? config?.authorLlm?.model || config?.model
				: config?.model
		setComposeState({ phase: 'composing', modelHint })
		try {
			const result = await composeSkill()
			setComposeState({ phase: 'ready', result })
		} catch (err) {
			const msg = err instanceof Error ? err.message : String(err)
			console.error('[SidePanel] composeSkill failed:', err)
			setComposeState({ phase: 'failed', error: msg })
		}
	}, [composeSkill, config])

	const handleCancelCompose = useCallback(() => {
		cancelCompose()
		setComposeState({ phase: 'idle' })
	}, [cancelCompose])

	const handleCloseCompose = useCallback(() => {
		// If the LLM is still running, cancel it so the abort signal fires.
		if (composeState.phase === 'composing') {
			cancelCompose()
		}
		setComposeState({ phase: 'idle' })
	}, [cancelCompose, composeState.phase])

	// Auto-compose: when the explorer finishes a recording, hand the trace to
	// the Author LLM without making the user click a button. Skip when there's
	// nothing to compose (no atoms / macros yet) — composeSkill would throw
	// and the failed-state drawer would feel like noise.
	const autoComposedRef = useRef(false)
	useEffect(() => {
		if (mode !== 'explorer') return
		// Trigger auto-compose on both completion and failure — even a failed
		// exploration may have recorded useful macros/atoms worth composing.
		if (status !== 'completed' && status !== 'error') return
		if (autoComposedRef.current) return
		if (composeState.phase !== 'idle') return
		autoComposedRef.current = true
		void handleComposeSkill()
	}, [mode, status, composeState.phase, handleComposeSkill])

	// Reset the auto-compose latch on a new run so the next completion
	// triggers compose again.
	useEffect(() => {
		if (status === 'running' || status === 'idle') {
			autoComposedRef.current = false
		}
	}, [status])

	// --- View routing ---

	if (view.name === 'config') {
		return (
			<ConfigPanel
				config={config}
				onSave={async (newConfig) => {
					await configure(newConfig)
					setView({ name: 'chat' })
				}}
				onClose={() => setView({ name: 'chat' })}
			/>
		)
	}

	if (view.name === 'history') {
		return (
			<HistoryList
				onSelect={(id) => setView({ name: 'history-detail', sessionId: id })}
				onBack={() => setView({ name: 'chat' })}
				onRerun={runTask}
			/>
		)
	}

	if (view.name === 'history-detail') {
		return (
			<HistoryDetail
				sessionId={view.sessionId}
				onBack={() => setView({ name: 'history' })}
				onRerun={runTask}
			/>
		)
	}

	if (view.name === 'skills') {
		return (
			<SkillsLoader
				skills={loadedSkills}
				enabled={skillsEnabled}
				onLoad={async (file, options) => {
					const parsed = await loadSkillFromZip(file, options)
					toast.success('Skill 已加载', {
						description: `${parsed.frontmatter.name} · ${parsed.atoms.length} atoms / ${parsed.macros.length} macros`,
					})
					return parsed
				}}
				onUnload={(name) => {
					unloadSkill(name)
					toast.info('Skill 已移除', { description: name })
				}}
				onClearAll={() => {
					clearSkills()
					toast.info('已移除全部 skills')
				}}
				onEnabledChange={setSkillsEnabled}
				onCancel={() => setView({ name: 'chat' })}
			/>
		)
	}

	// --- Chat view ---

	const isRunning = status === 'running'
	const showEmptyState = !currentTask && history.length === 0 && !isRunning

	const skillsActive = loadedSkills.length > 0 && skillsEnabled

	const sharedHeaderExtras = (
		<>
			<Button
				variant={skillsActive ? 'default' : 'ghost'}
				size="icon-sm"
				onClick={() => setView({ name: 'skills' })}
				className="cursor-pointer relative"
				aria-label="Skills"
				title={
					loadedSkills.length === 0
						? '加载 Skill (ZIP)'
						: skillsEnabled
							? `已启用 ${loadedSkills.length} 个 skill`
							: `${loadedSkills.length} 个 skill 已加载但未启用`
				}
			>
				<Library
					className={[
						'size-3.5 transition-transform',
						loadedSkills.length > 0 && !skillsEnabled ? 'opacity-50' : '',
					].join(' ')}
				/>
				{loadedSkills.length > 0 && (
					<span
						aria-hidden
						className="absolute -top-0.5 -right-0.5 min-w-[14px] h-[14px] px-1 rounded-full text-[9px] font-mono font-semibold flex items-center justify-center bg-primary text-primary-foreground"
					>
						{loadedSkills.length}
					</span>
				)}
			</Button>
			<Button
				variant="ghost"
				size="icon-sm"
				onClick={() => setView({ name: 'history' })}
				className="cursor-pointer"
				aria-label="History"
				title="History"
			>
				<History className="size-3.5" />
			</Button>
			<Button
				variant="ghost"
				size="icon-sm"
				onClick={() => setView({ name: 'config' })}
				className="cursor-pointer"
				aria-label="Settings"
				title="Settings"
			>
				<Settings className="size-3.5" />
			</Button>
		</>
	)

	if (mode === 'explorer' && showEmptyState) {
		return (
			<RecordingSetup
				onSubmit={(markdown) => runTask(markdown)}
				onCancel={() => setMode('agent')}
				headerExtras={sharedHeaderExtras}
			/>
		)
	}

	return (
		<div data-mode={mode} className="relative flex flex-col h-screen bg-background">
			<MotionOverlay active={isRunning} />
			{/* Header */}
			<header className="flex items-center justify-between border-b px-3 py-2">
				<div className="flex items-center gap-2">
					<Logo className="size-5" />
					<span className="text-sm font-medium">
						{mode === 'explorer' ? '🧠 智能学习中' : 'Page Agent Ext'}
					</span>
				</div>
				<div className="flex items-center gap-1">
					<StatusDot status={status} />
					<Button
						variant={mode === 'explorer' ? 'default' : 'ghost'}
						size="icon-sm"
						onClick={toggleExplorer}
						className="cursor-pointer"
						aria-label="Toggle learning mode"
						title={
							mode === 'explorer'
								? '智能学习模式：开启（点击关闭）'
								: '智能学习模式：关闭（点击让 agent 自主探索本站）'
						}
					>
						<Search className="size-3.5" />
					</Button>
					{sharedHeaderExtras}
				</div>
			</header>

			{/* Content */}
			<main className="flex-1 overflow-hidden flex flex-col">
				{/* Tabs bird's-eye view — only meaningful with 2+ tabs. */}
				<TabsTimeline tabs={tabs} currentTabId={currentTabId} stepsByTab={stepsByTab} />

				{/* Skills banner — surfaces the fact that loaded skills are
				    influencing the agent. */}
				{loadedSkills.length > 0 && mode !== 'explorer' && (
					<button
						type="button"
						onClick={() => setView({ name: 'skills' })}
						className={[
							'border-b px-3 py-1.5 transition-colors flex items-center gap-2 text-left cursor-pointer',
							skillsEnabled ? 'bg-primary/5 hover:bg-primary/10' : 'bg-muted/40 hover:bg-muted/60',
						].join(' ')}
					>
						<Library
							className={[
								'size-3 shrink-0',
								skillsEnabled ? 'text-primary' : 'text-muted-foreground',
							].join(' ')}
						/>
						<div className="text-[10px] text-muted-foreground truncate flex-1">
							<span className="font-mono text-foreground">
								{loadedSkills.length === 1
									? loadedSkills[0].frontmatter.name
									: `${loadedSkills.length} skills`}
							</span>
							<span>
								{' '}
								· {loadedSkills.reduce((sum, s) => sum + s.atoms.length, 0)} atoms /{' '}
								{loadedSkills.reduce((sum, s) => sum + s.macros.length, 0)} macros
							</span>
							{!skillsEnabled && (
								<span className="ml-1 px-1 py-px rounded bg-muted text-[9px] uppercase tracking-wide">
									已禁用
								</span>
							)}
						</div>
						<span className="text-[10px] text-muted-foreground">查看</span>
					</button>
				)}

				{/* Current task */}
				{currentTask && (
					<div className="border-b px-3 py-2 bg-muted/30">
						<div className="text-[10px] text-muted-foreground uppercase tracking-wide">Task</div>
						<div className="text-xs font-medium truncate" title={currentTask}>
							{currentTask}
						</div>
					</div>
				)}

				{/* History */}
				<div ref={historyRef} className="flex-1 overflow-y-auto p-3 space-y-2">
					{showEmptyState && <EmptyState />}

					{history.map((event, index) => (
						<EventCard key={index} event={event} />
					))}

					{/* Activity indicator at bottom */}
					{activity && <ActivityCard activity={activity} />}
				</div>
			</main>

			{/* Input */}
			<footer className="border-t p-3">
				<InputGroup className="relative rounded-lg">
					<InputGroupTextarea
						ref={textareaRef}
						placeholder={
							skillsActive
								? `描述任务…(已挂载 ${loadedSkills.reduce((sum, s) => sum + s.macros.length, 0)} 个业务工具，Enter 发送)`
								: '描述要 agent 完成的任务…(Enter 发送)'
						}
						value={inputValue}
						onChange={(e) => setInputValue(e.target.value)}
						onKeyDown={handleKeyDown}
						disabled={isRunning}
						className="text-xs pr-12 min-h-10"
					/>
					<InputGroupAddon align="inline-end" className="absolute bottom-0 right-0">
						{isRunning ? (
							<InputGroupButton
								size="icon-sm"
								variant="destructive"
								onClick={handleStop}
								className="size-7"
								aria-label="Stop task"
								title="Stop task"
							>
								<Square className="size-3" />
							</InputGroupButton>
						) : (
							<InputGroupButton
								size="icon-sm"
								variant="default"
								onClick={() => handleSubmit()}
								disabled={!inputValue.trim()}
								className="size-7 cursor-pointer"
								aria-label="Send"
								title="Send"
							>
								<Send className="size-3" />
							</InputGroupButton>
						)}
					</InputGroupAddon>
				</InputGroup>
			</footer>

			{/* Ask user modal — overlays the chat view when agent calls ask_user */}
			{pendingQuestion && (
				<AskUserModal
					key={pendingQuestion.id}
					question={pendingQuestion.question}
					onAnswer={answerQuestion}
				/>
			)}

			{/* Compose Skill drawer — overlays the chat view while the Author
			    LLM is synthesizing or while the user previews / edits the
			    draft. Idle phase renders nothing. */}
			<ComposeSkillDrawer
				state={composeState}
				onCancel={handleCancelCompose}
				onRetry={handleComposeSkill}
				onClose={handleCloseCompose}
			/>

			{/* Macro deposit ceremony — pinned to chat root so each crystal can
			    fly from bottom-right toward the skills button in the header. */}
			{crystals.map((c) => (
				<MacroCrystal
					key={c.id}
					id={c.id}
					name={c.name}
					stepCount={c.stepCount}
					onComplete={handleCrystalComplete}
				/>
			))}

			{/* Stuck card — only shown after consecutive failures. AskUserModal
			    takes precedence if both happen to be queued (unusual, but the
			    ask_user channel is more authoritative). */}
			{stuckPersona && !pendingQuestion && (
				<AgentStuckCard
					persona={stuckPersona}
					onHelp={handleStuckHelp}
					onDismiss={handleStuckDismiss}
				/>
			)}

			<Toaster richColors closeButton position="top-center" />
		</div>
	)
}
