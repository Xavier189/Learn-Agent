/**
 * MultiPageExplorer
 *
 * Extension-side counterpart of MultiPageAgent, configured for autonomous
 * learning. Reuses TabsController + RemotePageController for real browser
 * interaction, but overrides click/input/select tools to capture stable
 * locators and adds learning meta-tools (begin_macro, end_macro,
 * annotate_atom, snapshot_state, ask_user).
 *
 * Once the agent finishes a learning task, the recorded session is folded
 * into a ToolSetManifest via `buildManifest()` — that manifest is the input
 * the Skill Author LLM reads to synthesise a SKILL.md + atoms.json bundle
 * (see `composeSkillWithLLM`). The user never sees raw manifest JSON; the
 * extension only ships SKILL ZIPs.
 */
import { type AgentConfig, PageAgentCore } from '@page-agent/core'
import { EXPLORER_SYSTEM_PROMPT, Recorder, buildExplorerTools } from '@page-agent/explorer'
import { type ToolSetManifest, parseManifest } from '@page-agent/toolset'

import { RemotePageController } from './RemotePageController'
import { TabsController } from './TabsController'
import { createTabTools } from './tabTools'

function detectLanguage(): 'en-US' | 'zh-CN' {
	const lang = navigator.language || navigator.languages?.[0] || 'en-US'
	return lang.startsWith('zh') ? 'zh-CN' : 'en-US'
}

export interface MultiPageExplorerConfig extends AgentConfig {
	includeInitialTab?: boolean
	experimentalIncludeAllTabs?: boolean
	/** Stable site identifier saved into the manifest. Auto-inferred if absent. */
	site?: string
	/** Optional human-readable description saved into the manifest. */
	siteDescription?: string
}

export class MultiPageExplorer extends PageAgentCore {
	readonly recorder: Recorder
	readonly site: string
	readonly tabsController: TabsController

	constructor(config: MultiPageExplorerConfig) {
		const tabsController = new TabsController()
		const pageController = new RemotePageController(tabsController)

		const site = config.site ?? location.hostname + location.pathname
		const recorder = new Recorder({
			site,
			description: config.siteDescription,
		})

		// Merge tab tools + explorer tools. Explorer tools override the
		// PageAgentCore defaults for click/input/select.
		const explorerTools = buildExplorerTools(recorder)
		const tabTools = createTabTools(tabsController)
		const customTools = { ...tabTools, ...explorerTools }

		const language = config.language ?? detectLanguage()
		const includeInitialTab = config.includeInitialTab ?? true
		const experimentalIncludeAllTabs = config.experimentalIncludeAllTabs ?? false

		let heartBeatInterval: null | number = null

		// Build the explorer system prompt. Keep PageAgentCore's built-in
		// prompt as the foundation (DOM mechanics), then layer the learning
		// instructions as additional guidance via instructions.system.
		const systemInstructions = [EXPLORER_SYSTEM_PROMPT, config.instructions?.system?.trim()]
			.filter(Boolean)
			.join('\n\n---\n\n')

		super({
			...config,
			pageController: pageController as any,
			customTools: customTools,
			language,
			instructions: {
				...config.instructions,
				system: systemInstructions,
			},

			onBeforeTask: async (agent) => {
				await tabsController.init(agent.task, { includeInitialTab, experimentalIncludeAllTabs })

				heartBeatInterval = window.setInterval(() => {
					chrome.storage.local.set({ agentHeartbeat: Date.now() })
				}, 1_000)

				await chrome.storage.local.set({ isAgentRunning: true })
			},

			onAfterTask: async () => {
				if (heartBeatInterval) {
					window.clearInterval(heartBeatInterval)
					heartBeatInterval = null
				}
				await chrome.storage.local.set({ isAgentRunning: false })
			},

			onBeforeStep: async () => {
				if (!tabsController.currentTabId) return
				await tabsController.waitUntilTabLoaded(tabsController.currentTabId!)
			},

			onDispose: () => {
				if (heartBeatInterval) {
					window.clearInterval(heartBeatInterval)
					heartBeatInterval = null
				}
				chrome.storage.local.set({ isAgentRunning: false })
				tabsController.dispose()
			},
		})

		this.recorder = recorder
		this.site = site
		this.tabsController = tabsController
	}

	/**
	 * Freeze the current learning session into a validated ToolSetManifest.
	 * The manifest is an internal compile target — it is never exposed to
	 * users directly; the Author LLM consumes it to synthesise a SKILL.md
	 * bundle (see `composeSkillWithLLM`).
	 */
	buildManifest(version = '0.1.0'): ToolSetManifest {
		const raw = this.recorder.buildManifest(version)
		return parseManifest(raw)
	}
}
