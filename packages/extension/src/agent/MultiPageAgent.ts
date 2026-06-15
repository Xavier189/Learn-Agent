import { type AgentConfig, PageAgentCore } from '@page-agent/core'
import { type ParsedSkill, skillsToTools } from '@page-agent/skills'

import { RemotePageController } from './RemotePageController'
import { TabsController } from './TabsController'
import SYSTEM_PROMPT from './system_prompt.md?raw'
import { createTabTools } from './tabTools'

/** Detect user language from browser settings */
function detectLanguage(): 'en-US' | 'zh-CN' {
	const lang = navigator.language || navigator.languages?.[0] || 'en-US'
	return lang.startsWith('zh') ? 'zh-CN' : 'en-US'
}

interface MultiPageAgentConfig extends AgentConfig {
	includeInitialTab?: boolean
	experimentalIncludeAllTabs?: boolean
	/**
	 * Phase 1 skills surface. Each entry contributes its atoms / macros and a
	 * SKILL.md preamble to the agent's system prompt. The host's tab tools are
	 * always layered on top via `extraTools`.
	 */
	skills?: ParsedSkill[]
}

/**
 * MultiPageAgent
 * - use with extension
 * - can be used from a side panel or a content script
 * - optionally enriched with one or more loaded Skills
 */
export class MultiPageAgent extends PageAgentCore {
	readonly tabsController: TabsController

	constructor(config: MultiPageAgentConfig) {
		// multi page controller
		const tabsController = new TabsController()
		const pageController = new RemotePageController(tabsController)
		const tabTools = createTabTools(tabsController)

		// system prompt - auto-detect language if not specified
		const language = config.language ?? detectLanguage()
		const targetLanguage = language === 'zh-CN' ? '中文' : 'English'
		const systemPrompt = SYSTEM_PROMPT.replace(
			/Default working language: \*\*.*?\*\*/,
			`Default working language: **${targetLanguage}**`
		)

		// Tool surface assembly:
		//   - Default: tabTools only.
		//   - skills (Phase 1 path): compile via skillsToTools, host tab tools
		//     layered on top via extraTools so they win on name conflicts.
		let customTools: Record<string, any> = tabTools
		let extraInstructions: string | undefined = config.instructions?.system
		if (config.skills && config.skills.length > 0) {
			const built = skillsToTools(config.skills, {
				extraTools: tabTools,
				extraSystemInstructions: config.instructions?.system,
				strict: false,
			})
			customTools = built.customTools
			extraInstructions = built.systemInstructions
		}

		const includeInitialTab = config.includeInitialTab ?? true
		const experimentalIncludeAllTabs = config.experimentalIncludeAllTabs ?? false

		/**
		 * When the agent is in side-panel and user closed the side-panel.
		 * There is no chance for isAgentRunning to be set false.
		 * (unload event doesn't work well in side panel.)
		 * (I'm trying not to use long-lived connection because the lifecycle of a sw is hard to predict.)
		 * This heartbeat mechanism acts as a backup.
		 */
		let heartBeatInterval: null | number = null

		super({
			...config,
			pageController: pageController as any,
			customTools,
			customSystemPrompt: systemPrompt,
			instructions: extraInstructions
				? { ...config.instructions, system: extraInstructions }
				: config.instructions,

			onBeforeTask: async (agent) => {
				await tabsController.init(agent.task, { includeInitialTab, experimentalIncludeAllTabs })

				heartBeatInterval = window.setInterval(() => {
					chrome.storage.local.set({
						agentHeartbeat: Date.now(),
					})
				}, 1_000)

				await chrome.storage.local.set({
					isAgentRunning: true,
				})
			},

			onAfterTask: async () => {
				if (heartBeatInterval) {
					window.clearInterval(heartBeatInterval)
					heartBeatInterval = null
				}

				await chrome.storage.local.set({
					isAgentRunning: false,
				})
			},

			onBeforeStep: async (agent) => {
				if (!tabsController.currentTabId) return
				// make sure the current tab is loaded before the step starts
				await tabsController.waitUntilTabLoaded(tabsController.currentTabId!)
			},

			onDispose: () => {
				if (heartBeatInterval) {
					window.clearInterval(heartBeatInterval)
					heartBeatInterval = null
				}

				chrome.storage.local.set({
					isAgentRunning: false,
				})

				tabsController.dispose()
			},
		})

		this.tabsController = tabsController
	}
}
