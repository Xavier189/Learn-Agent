/**
 * React hook for using AgentController
 *
 * Two modes:
 *   - 'agent'    : free-form task. Optionally enriched with one or more loaded
 *                  Skills whose macros become preferred shortcuts on top of
 *                  native DOM tools.
 *   - 'explorer' : an autonomous learning session via MultiPageExplorer
 *                  (records a session and, on completion, hands it to the
 *                  Author LLM to synthesise a SKILL.md bundle).
 *
 * Skills can be loaded/unloaded any time; agent mode picks them up on the next
 * instantiation. The hook only ever talks to the agent through a `skills`
 * surface — there is no separate "manifest" path any more.
 */
import type {
	AgentActivity,
	AgentStatus,
	ExecutionResult,
	HistoricalEvent,
	SupportedLanguage,
} from '@page-agent/core'
import { LLM, type LLMConfig } from '@page-agent/llms'
import {
	type AppliedDraft,
	type ParsedSkill,
	type SkillDraft,
	SkillNameConflictError,
	type SynthesisTrace,
	applyDraftToManifest,
	buildSynthesisTrace,
	composeSkillWithLLM,
	parseSkillZip,
} from '@page-agent/skills'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { MultiPageAgent } from './MultiPageAgent'
import { MultiPageExplorer } from './MultiPageExplorer'
import type { RemotePageController } from './RemotePageController'
import type { TabMeta } from './TabsController'
import { DEMO_CONFIG, SITE_CONFIGS, migrateLegacyEndpoint } from './constants'

function buildSiteCredentialsPrompt(): string | undefined {
	const sites = Object.values(SITE_CONFIGS).filter((s) => s.url || s.username)
	if (sites.length === 0) return undefined

	const lines = sites.map(
		(s) => `- ${s.name}: URL=${s.url}, 用户名=${s.username}, 密码=${s.password}`
	)
	return `已配置的业务系统账号：\n${lines.join('\n')}`
}

/** Language preference: undefined means follow system */
export type LanguagePreference = SupportedLanguage | undefined

export type AgentMode = 'agent' | 'explorer'

export interface AdvancedConfig {
	maxSteps?: number
	systemInstruction?: string
	experimentalLlmsTxt?: boolean
	experimentalIncludeAllTabs?: boolean
	disableNamedToolChoice?: boolean
	visionSubAgentEnabled?: boolean
}

/**
 * Author-LLM configuration. When `useMainModel` is true (or the whole block
 * is missing), the Compose Skill flow falls back to the main `LLMConfig`.
 * Individual fields fall back to the main config when left blank, so the
 * user can override only the model name (or only the apiKey, etc.).
 */
export interface AuthorLLMConfig {
	useMainModel?: boolean
	baseURL?: string
	model?: string
	apiKey?: string
}

export interface ExtConfig extends LLMConfig, AdvancedConfig {
	language?: LanguagePreference
	authorLlm?: AuthorLLMConfig
}

/** Result returned by `composeSkill()` — feeds the ComposeSkillDrawer. */
export interface ComposedSkill extends AppliedDraft {
	draft: SkillDraft
	trace: SynthesisTrace
	/** Display name of the model that produced this draft (for the UI). */
	modelName: string
}

/** Pending ask_user question awaiting a sidepanel answer. */
export interface PendingQuestion {
	id: string
	question: string
	resolve: (answer: string) => void
}

export interface UseAgentResult {
	status: AgentStatus
	history: HistoricalEvent[]
	activity: AgentActivity | null
	currentTask: string
	config: ExtConfig | null
	mode: AgentMode
	/** Skills uploaded as ZIP or auto-composed from an explorer session. */
	loadedSkills: ParsedSkill[]
	/** Master switch for all loaded skills. */
	skillsEnabled: boolean
	pendingQuestion: PendingQuestion | null
	/** Tabs currently tracked by the agent's TabsController. Empty when idle. */
	tabs: TabMeta[]
	/** Tab the agent is currently driving, or null when idle / between agents. */
	currentTabId: number | null
	execute: (task: string) => Promise<ExecutionResult>
	stop: () => void
	configure: (config: ExtConfig) => Promise<void>
	setMode: (mode: AgentMode) => void
	/**
	 * Hand the recorded session off to the Author LLM and return a draft Skill
	 * spec. Throws when called outside explorer mode or when no recording
	 * exists. The caller is expected to render the draft in a preview UI
	 * before triggering the actual ZIP download.
	 */
	composeSkill: () => Promise<ComposedSkill>
	/** Abort an in-flight `composeSkill()` call. */
	cancelCompose: () => void
	/**
	 * Parse and register a skill ZIP. Throws on duplicate `name` unless
	 * `replace` is true; the UI uses that signal to confirm overwrites.
	 */
	loadSkillFromZip: (file: File, options?: { replace?: boolean }) => Promise<ParsedSkill>
	unloadSkill: (name: string) => void
	clearSkills: () => void
	setSkillsEnabled: (enabled: boolean) => void
	answerQuestion: (answer: string) => void
	/**
	 * Flash a "macro begin/end" ribbon across the main-world mask.
	 * Invoked from the sidepanel when it detects an end_macro activity so the
	 * page surface shows a celebratory sweep at the same moment the
	 * MacroCrystal animates inside the panel.
	 */
	announceMacroBoundary: (name: string, phase: 'begin' | 'end') => void
}

export function useAgent(): UseAgentResult {
	const agentRef = useRef<MultiPageAgent | MultiPageExplorer | null>(null)
	const [status, setStatus] = useState<AgentStatus>('idle')
	const [history, setHistory] = useState<HistoricalEvent[]>([])
	const [activity, setActivity] = useState<AgentActivity | null>(null)
	const [currentTask, setCurrentTask] = useState('')
	const [config, setConfig] = useState<ExtConfig | null>(null)
	const [mode, setModeState] = useState<AgentMode>('agent')
	const [loadedSkills, setLoadedSkillsState] = useState<ParsedSkill[]>([])
	const [skillsEnabled, setSkillsEnabledState] = useState<boolean>(true)
	const [pendingQuestion, setPendingQuestion] = useState<PendingQuestion | null>(null)
	const [tabs, setTabs] = useState<TabMeta[]>([])
	const [currentTabId, setCurrentTabId] = useState<number | null>(null)
	const composeAbortRef = useRef<AbortController | null>(null)
	/** Explorer site hostname extracted from recording task form's entryUrl */
	const explorerSiteRef = useRef<string | undefined>(undefined)

	useEffect(() => {
		chrome.storage.local
			.get([
				'llmConfig',
				'language',
				'advancedConfig',
				'agentMode',
				'loadedSkills',
				'skillsEnabled',
				'authorLlmConfig',
			])
			.then((result) => {
				let llmConfig = (result.llmConfig as LLMConfig) ?? DEMO_CONFIG
				const language = (result.language as SupportedLanguage) || undefined
				const advancedConfig = (result.advancedConfig as AdvancedConfig) ?? {}
				const authorLlm = (result.authorLlmConfig as AuthorLLMConfig | undefined) ?? undefined
				// Legacy values 'executor' and the boolean flag both collapse to 'agent'
				// — the executor mode no longer exists as a distinct UI state.
				const rawMode = result.agentMode
				const savedMode: AgentMode =
					rawMode === 'explorer' || result.explorerMode === true ? 'explorer' : 'agent'

				// Auto-migrate legacy testing endpoints
				const migrated = migrateLegacyEndpoint(llmConfig)
				if (migrated !== llmConfig) {
					llmConfig = migrated
					chrome.storage.local.set({ llmConfig: migrated })
				} else if (!result.llmConfig) {
					chrome.storage.local.set({ llmConfig: DEMO_CONFIG })
				}

				setModeState(savedMode)

				// Restore skills. Each entry is a ParsedSkill that was already
				// validated when the user uploaded (or auto-composed) it —
				// persisted state is trusted, but we still drop entries that
				// cannot be revived rather than crashing the panel.
				if (Array.isArray(result.loadedSkills)) {
					const restored: ParsedSkill[] = []
					for (const entry of result.loadedSkills as ParsedSkill[]) {
						if (
							entry &&
							typeof entry === 'object' &&
							entry.frontmatter?.name &&
							Array.isArray(entry.atoms)
						) {
							restored.push(entry)
						}
					}
					setLoadedSkillsState(restored)
				}
				if (typeof result.skillsEnabled === 'boolean') {
					setSkillsEnabledState(result.skillsEnabled)
				}

				setConfig({ ...llmConfig, ...advancedConfig, language, authorLlm })
			})
	}, [])

	// Materialise the agent's effective skill surface. Recomputed only when
	// its real inputs change so a stable identity flows through to the agent
	// rebuild effect.
	const effectiveSkills = useMemo<ParsedSkill[]>(
		() => (skillsEnabled ? loadedSkills : []),
		[loadedSkills, skillsEnabled]
	)

	// Extract explorer site from recording task form when entering explorer mode
	useEffect(() => {
		if (mode !== 'explorer') {
			explorerSiteRef.current = undefined
			return
		}
		chrome.storage.local.get(['recordingTaskForm']).then((result) => {
			const form = result.recordingTaskForm as { system?: { entryUrl?: string } } | undefined
			if (form?.system?.entryUrl) {
				try {
					const url = new URL(form.system.entryUrl)
					explorerSiteRef.current = url.hostname
				} catch {
					// Invalid URL, leave site undefined
				}
			}
		})
	}, [mode])

	useEffect(() => {
		if (!config) return

		const { systemInstruction, ...agentConfig } = config
		const siteCredentials = buildSiteCredentialsPrompt()
		const combinedInstruction = [systemInstruction, siteCredentials].filter(Boolean).join('\n\n')

		let agent: MultiPageAgent | MultiPageExplorer
		if (mode === 'explorer') {
			agent = new MultiPageExplorer({
				...agentConfig,
				site: explorerSiteRef.current,
				skills: effectiveSkills,
				instructions: combinedInstruction ? { system: combinedInstruction } : undefined,
				visionSubAgent: agentConfig.visionSubAgentEnabled
					? {
							enabled: true,
							model: agentConfig.model,
							apiKey: agentConfig.apiKey,
							baseURL: agentConfig.baseURL,
						}
					: undefined,
			})
		} else {
			agent = new MultiPageAgent({
				...agentConfig,
				// Phase 1 path: feed everything through the skills surface.
				// Empty array == no skill knowledge, identical to the previous
				// "no manifest" default.
				skills: effectiveSkills,
				instructions: combinedInstruction ? { system: combinedInstruction } : undefined,
				visionSubAgent: agentConfig.visionSubAgentEnabled
					? {
							enabled: true,
							model: agentConfig.model,
							apiKey: agentConfig.apiKey,
							baseURL: agentConfig.baseURL,
						}
					: undefined,
			})
		}

		// Wire the ask_user channel to a sidepanel-rendered modal. Without
		// this, ask_user would be auto-disabled by PageAgentCore at execute()
		// time.
		agent.onAskUser = (question: string) =>
			new Promise<string>((resolve) => {
				const id = `q_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
				setPendingQuestion({ id, question, resolve })
			})

		agentRef.current = agent

		const handleStatusChange = () => {
			const newStatus = agent.status as AgentStatus
			setStatus(newStatus)
			if (newStatus === 'idle' || newStatus === 'completed' || newStatus === 'error') {
				setActivity(null)
				setPendingQuestion(null)
			}
		}

		const handleHistoryChange = () => {
			setHistory([...agent.history])
		}

		const handleActivity = (e: Event) => {
			const newActivity = (e as CustomEvent).detail as AgentActivity
			setActivity(newActivity)
		}

		agent.addEventListener('statuschange', handleStatusChange)
		agent.addEventListener('historychange', handleHistoryChange)
		agent.addEventListener('activity', handleActivity)

		// Subscribe to tab list / current-tab changes so the sidepanel can
		// paint TabsTimeline. We also seed an immediate snapshot — `tabschange`
		// only fires *on change*, so without seeding, a fast init can finish
		// before our listener is attached.
		const handleTabsChange = () => {
			setTabs(agent.tabsController.getTabs())
			setCurrentTabId(agent.tabsController.currentTabId)
		}
		agent.tabsController.addEventListener('tabschange', handleTabsChange)
		handleTabsChange()

		// Push the current mode to the main-world mask so the SVG trajectory
		// layer's accent matches the sidepanel's brand-accent. The mask lives
		// in the page's main world, but the dispatch hops through the
		// background → content-script bridge in RemotePageController.
		void (agent.pageController as unknown as RemotePageController)
			.setMaskMode(mode)
			.catch((err: unknown) => console.warn('[useAgent] setMaskMode failed:', err))

		return () => {
			agent.removeEventListener('statuschange', handleStatusChange)
			agent.removeEventListener('historychange', handleHistoryChange)
			agent.removeEventListener('activity', handleActivity)
			agent.tabsController.removeEventListener('tabschange', handleTabsChange)
			agent.dispose()
		}
	}, [config, mode, effectiveSkills])

	const execute = useCallback(async (task: string) => {
		const agent = agentRef.current
		if (!agent) throw new Error('Agent not initialized')

		setCurrentTask(task)
		setHistory([])
		return agent.execute(task)
	}, [])

	const stop = useCallback(() => {
		agentRef.current?.stop()
	}, [])

	const setMode = useCallback((nextMode: AgentMode) => {
		chrome.storage.local.set({ agentMode: nextMode })
		setModeState(nextMode)
	}, [])

	const composeSkill = useCallback(async (): Promise<ComposedSkill> => {
		const agent = agentRef.current
		if (!(agent instanceof MultiPageExplorer)) {
			throw new Error('composeSkill is only available in explorer mode. Toggle to Explorer first.')
		}
		if (!config) throw new Error('LLM is not configured.')

		const manifest = agent.buildManifest()
		if (manifest.atoms.length === 0 && manifest.macros.length === 0) {
			throw new Error('Nothing to compose yet — record at least one interaction first.')
		}

		const recordedAtoms = agent.recorder.getAtoms()
		const recordedMacros: { id: string; name: string }[] = []
		// Recorder doesn't expose its `macros` array publicly, but each
		// RecordedAtom carries the macroId it was captured under. We can
		// reconstruct the id→name map from the ids that appear in `atoms`
		// joined with `manifest.macros[].name` ordinally — but that's fragile
		// across closed/skipped macros. Instead, treat macroId as opaque and
		// only show macroName in the trace when the recorder can resolve it.
		// For now, fall back to "macro_<n>" → manifest.macros[n].name by
		// position, which matches how the recorder fills its array in order.
		for (let i = 0; i < manifest.macros.length; i++) {
			recordedMacros.push({ id: `macro_${i + 1}`, name: manifest.macros[i].name })
		}

		const trace = buildSynthesisTrace({
			manifest,
			rawAtoms: recordedAtoms.map((a) => ({
				id: a.id,
				action: a.action,
				elementText: a.elementText,
				paramSample: a.params,
				macroId: a.macroId,
			})),
			recordedMacros,
			history: agent.history as unknown as Parameters<typeof buildSynthesisTrace>[0]['history'],
			taskBrief: currentTask,
		})

		const llmConfig = resolveAuthorLlmConfig(config)
		const llm = new LLM(llmConfig)
		const ac = new AbortController()
		composeAbortRef.current = ac
		try {
			const draft = await composeSkillWithLLM(trace, { llm, abortSignal: ac.signal })
			const applied = applyDraftToManifest(manifest, draft)
			return { ...applied, draft, trace, modelName: llmConfig.model }
		} finally {
			composeAbortRef.current = null
		}
	}, [config, currentTask])

	const cancelCompose = useCallback(() => {
		composeAbortRef.current?.abort()
		composeAbortRef.current = null
	}, [])

	const loadSkillFromZip = useCallback(
		async (file: File, options: { replace?: boolean } = {}): Promise<ParsedSkill> => {
			// Parse first; only mutate state on success so a malformed ZIP can't
			// corrupt the persisted skill list.
			const parsed = await parseSkillZip(file, { fileName: file.name })

			let next: ParsedSkill[] = []
			setLoadedSkillsState((prev) => {
				const existingIdx = prev.findIndex((s) => s.frontmatter.name === parsed.frontmatter.name)
				if (existingIdx >= 0 && !options.replace) {
					// Surface the conflict synchronously so the UI can decide
					// whether to prompt the user before retrying with replace.
					throw new SkillNameConflictError(parsed.frontmatter.name)
				}
				if (existingIdx >= 0) {
					next = prev.slice()
					next[existingIdx] = parsed
				} else {
					next = [...prev, parsed]
				}
				return next
			})
			// Persist the post-update list. We compute it inside the setter so
			// repeated rapid uploads can't race and overwrite each other.
			chrome.storage.local.set({ loadedSkills: next, skillsEnabled: true })
			setSkillsEnabledState(true)
			return parsed
		},
		[]
	)

	const unloadSkill = useCallback((name: string) => {
		setLoadedSkillsState((prev) => {
			const next = prev.filter((s) => s.frontmatter.name !== name)
			chrome.storage.local.set({ loadedSkills: next })
			return next
		})
	}, [])

	const clearSkills = useCallback(() => {
		setLoadedSkillsState([])
		chrome.storage.local.set({ loadedSkills: [] })
	}, [])

	const setSkillsEnabled = useCallback((enabled: boolean) => {
		chrome.storage.local.set({ skillsEnabled: enabled })
		setSkillsEnabledState(enabled)
	}, [])

	const answerQuestion = useCallback(
		(answer: string) => {
			if (pendingQuestion) {
				pendingQuestion.resolve(answer)
				setPendingQuestion(null)
			}
		},
		[pendingQuestion]
	)

	const announceMacroBoundary = useCallback((name: string, phase: 'begin' | 'end') => {
		const agent = agentRef.current
		if (!agent) return
		void (agent.pageController as unknown as RemotePageController)
			.announceMacroBoundary(name, phase)
			.catch((err: unknown) => console.warn('[useAgent] announceMacroBoundary failed:', err))
	}, [])

	const configure = useCallback(
		async ({
			language,
			maxSteps,
			systemInstruction,
			experimentalLlmsTxt,
			experimentalIncludeAllTabs,
			disableNamedToolChoice,
			visionSubAgentEnabled,
			authorLlm,
			...llmConfig
		}: ExtConfig) => {
			await chrome.storage.local.set({ llmConfig })
			if (language) {
				await chrome.storage.local.set({ language })
			} else {
				await chrome.storage.local.remove('language')
			}
			const advancedConfig: AdvancedConfig = {
				maxSteps,
				systemInstruction,
				experimentalLlmsTxt,
				experimentalIncludeAllTabs,
				disableNamedToolChoice,
				visionSubAgentEnabled,
			}
			await chrome.storage.local.set({ advancedConfig })
			if (authorLlm) {
				await chrome.storage.local.set({ authorLlmConfig: authorLlm })
			} else {
				await chrome.storage.local.remove('authorLlmConfig')
			}
			setConfig({ ...llmConfig, ...advancedConfig, language, authorLlm })
		},
		[]
	)

	return {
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
	}
}

/**
 * Pick the LLM config to use for the Skill-Author flow. When the user has
 * not opted out, individual fields fall back to the main config so they
 * can override only what they need (e.g. swap to a stronger model while
 * keeping the same baseURL/apiKey).
 */
function resolveAuthorLlmConfig(config: ExtConfig): LLMConfig {
	const main: LLMConfig = {
		baseURL: config.baseURL,
		model: config.model,
		apiKey: config.apiKey,
		temperature: config.temperature,
		disableNamedToolChoice: config.disableNamedToolChoice,
	}
	const a = config.authorLlm
	if (!a || a.useMainModel) return main
	return {
		...main,
		baseURL: a.baseURL?.trim() || main.baseURL,
		model: a.model?.trim() || main.model,
		apiKey: a.apiKey?.trim() || main.apiKey,
	}
}
