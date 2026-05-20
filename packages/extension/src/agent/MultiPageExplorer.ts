/**
 * MultiPageExplorer
 *
 * Extension-side counterpart of MultiPageAgent, configured for exploration
 * recording. Reuses TabsController + RemotePageController for real browser
 * interaction, but overrides click/input/select tools to capture stable
 * locators and adds exploration meta-tools (begin_macro, end_macro,
 * annotate_atom, snapshot_state).
 *
 * The recorded manifest can be retrieved via `getManifest()` or the
 * attached `recorder` instance.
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
		// prompt as the foundation (DOM mechanics), then layer the exploration
		// instructions as additional guidance — consistent with how
		// MultiPageAgent injects its own system_prompt via customSystemPrompt.
		// We do NOT use customSystemPrompt here because we want PageAgentCore's
		// default DOM semantics to stay active; explorer prompt goes via
		// instructions.system instead.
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
	}

	/**
	 * Freeze the current recording into a validated ToolSetManifest.
	 */
	buildManifest(version = '0.1.0'): ToolSetManifest {
		const raw = this.recorder.buildManifest(version)
		return parseManifest(raw)
	}

	/**
	 * Trigger a browser download of the current manifest.
	 */
	downloadManifest(version = '0.1.0', filename?: string): void {
		const manifest = this.buildManifest(version)
		const json = JSON.stringify(manifest, null, 2)
		const blob = new Blob([json], { type: 'application/json' })
		const url = URL.createObjectURL(blob)
		const a = document.createElement('a')
		a.href = url
		a.download = filename ?? `toolset-${slug(this.site)}-v${version}.json`
		a.click()
		URL.revokeObjectURL(url)
	}
}

function slug(s: string): string {
	return s.replace(/[^a-zA-Z0-9]+/g, '-').replace(/^-+|-+$/g, '')
}
