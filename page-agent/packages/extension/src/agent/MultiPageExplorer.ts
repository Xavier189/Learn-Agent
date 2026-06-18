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
import { type ParsedSkill } from '@page-agent/skills'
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
	/** Previously recorded skills — injected as context so the explorer can avoid re-exploring known flows. */
	skills?: ParsedSkill[]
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
		const existingKnowledge = buildExistingKnowledgeSummary(config.skills ?? [])
		const systemInstructions = [
			EXPLORER_SYSTEM_PROMPT,
			existingKnowledge,
			config.instructions?.system?.trim(),
		]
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

/**
 * Build a summary of existing skills for the explorer's system prompt.
 * Focuses on what states each skill can reach, not step-by-step details.
 */
function buildExistingKnowledgeSummary(skills: ParsedSkill[]): string {
	if (skills.length === 0) return ''

	const sections: string[] = [
		'EXISTING SKILLS — already recorded capabilities for this site.',
		'Do NOT re-record these flows (no begin_macro/end_macro).',
		'You may still execute the underlying actions (click, input) to navigate',
		'to starting points for NEW exploration. Focus on recording NEW capabilities',
		'not yet covered by the skills below.',
		'',
	]

	for (const skill of skills) {
		const fm = skill.frontmatter
		sections.push(`## ${fm.name} (v${fm.version})`)
		sections.push(`Description: ${fm.description}`)

		if (skill.bodyMarkdown.trim()) {
			sections.push('Workflow:')
			sections.push(skill.bodyMarkdown.trim())
		}

		if (skill.macros.length > 0) {
			for (const macro of skill.macros) {
				sections.push(`Macro: ${macro.name} — ${macro.description}`)
				const stepDescs = macro.steps.map((step, i) => {
					if (step.kind === 'atom') {
						const atom = skill.atoms.find((a) => a.name === step.atom)
						return `  ${i + 1}. ${step.atom} — ${atom?.description ?? 'no description'}`
					}
					return `  ${i + 1}. ${step.macro} (macro)`
				})
				sections.push(stepDescs.join('\n'))
			}
		}

		if (skill.states.length > 0) {
			sections.push(`Reaches states: ${skill.states.join(', ')}`)
		}

		sections.push('')
	}

	const allStates = [...new Set(skills.flatMap((s) => s.states))]
	if (allStates.length > 0) {
		sections.push(`All reachable states: ${allStates.join(', ')}`)
	}

	sections.push('')
	sections.push(
		'Do NOT re-record flows described above. You may repeat actions to reach new starting points,'
	)
	sections.push('but only RECORD (begin_macro/end_macro) NEW flows not covered by existing skills.')

	return sections.join('\n')
}
