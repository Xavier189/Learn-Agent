/**
 * Executor — turns a ToolSetManifest into the bits a PageAgentCore needs to
 * run an "informed" task: compiled tools + a tailored system prompt.
 *
 * Why a builder instead of a class:
 *   - PageAgentCore is highly configurable already. Wrapping it in another
 *     class would force-pick UI/runtime decisions that legitimately belong
 *     to the host (extension vs node, which mask, which heartbeat).
 *   - By returning a plain config patch, both the browser extension and a
 *     future node-side runtime can spread it into their own PageAgentCore
 *     constructor without inheriting any host-specific assumptions.
 *
 * Tool surface contract (default = ASSIST mode):
 *   - PageAgentCore's built-in raw DOM tools (click_element_by_index,
 *     input_text, select_dropdown_option, scroll, scroll_horizontally) stay
 *     visible. They are the agent's "native" way to interact with any page.
 *   - The manifest's macros are added on top as business-semantic shortcuts.
 *     The system prompt steers the LLM to PREFER macros when they fit, and
 *     fall back to native DOM tools when they don't.
 *   - Atoms (locator-bound primitive operations from the manifest) remain
 *     gated behind `reveal_atoms` — they are a recovery / power-user surface,
 *     not the default.
 *
 * Strict mode (`strict: true`):
 *   - Hides the raw DOM tools, forcing the LLM to route through macros and
 *     reveal_atoms. Useful when the manifest is comprehensive and you don't
 *     want the LLM second-guessing it.
 */
import type { AgentConfig, PageAgentTool } from '@page-agent/core'

import { type CompileOptions, type CompiledToolset, compileManifest } from './compile'
import { buildExecutorSystemPrompt } from './executor_prompt'
import type { ToolSetManifest } from './manifest'

/**
 * Built-in raw DOM tools that strict mode hides. These are the "index-based"
 * actions PageAgentCore ships with — they bypass the manifest's stable
 * locators entirely, so disabling them keeps the agent on the manifest's rails.
 */
const RAW_DOM_TOOL_NAMES = [
	'click_element_by_index',
	'input_text',
	'select_dropdown_option',
	'scroll',
	'scroll_horizontally',
] as const

export interface ExecutorBuildOptions extends CompileOptions {
	/**
	 * Extra tools to merge AFTER the manifest tools (e.g. tab tools, ask_user).
	 * Conflicting names are overridden by these — host tools win.
	 */
	extraTools?: Record<string, PageAgentTool | null>
	/**
	 * Extra system instructions appended after the executor prompt.
	 * Useful for host-specific rules ("you can also open new tabs via …").
	 */
	extraSystemInstructions?: string
	/**
	 * Strict mode hides PageAgentCore's raw DOM tools so the LLM is forced
	 * through macros / reveal_atoms. Default: false (assist mode — natives
	 * remain available, macros are advertised as preferred shortcuts).
	 */
	strict?: boolean
}

export interface ExecutorBuild {
	/** customTools to be passed into PageAgentCoreConfig.customTools */
	customTools: Record<string, PageAgentTool | null>
	/** system instructions to be passed into AgentConfig.instructions.system */
	systemInstructions: string
	/** The compiled toolset, exposed for inspection / debugging */
	compiled: CompiledToolset
	/** Whether strict mode was applied — useful for downstream UI hints. */
	strict: boolean
}

/**
 * Build the executor-specific bits from a manifest. The host is responsible
 * for instantiating PageAgentCore with these alongside its own pageController,
 * heartbeat, mask, and ask_user wiring.
 *
 * Example (extension side):
 *   const { customTools, systemInstructions } = buildExecutor(manifest, {
 *     extraTools: tabTools,
 *     extraSystemInstructions: existingHostSystemPrompt,
 *   })
 *   new PageAgentCore({ pageController, customTools, instructions: { system: systemInstructions } })
 */
export function buildExecutor(
	manifest: ToolSetManifest,
	options: ExecutorBuildOptions = {}
): ExecutorBuild {
	const { extraTools, extraSystemInstructions, strict = false, ...compileOptions } = options
	const compiled = compileManifest(manifest, compileOptions)

	const customTools: Record<string, PageAgentTool | null> = { ...compiled.tools }

	// Strict mode: drop the raw DOM tools so macros / reveal_atoms are the
	// only paths to the page. Assist mode: leave them as-is — the system
	// prompt is responsible for nudging the LLM to prefer macros.
	if (strict) {
		for (const name of RAW_DOM_TOOL_NAMES) {
			customTools[name] = null
		}
	}

	if (extraTools) {
		for (const [name, tool] of Object.entries(extraTools)) {
			customTools[name] = tool
		}
	}

	const systemInstructions = [
		buildExecutorSystemPrompt(manifest, { strict }),
		extraSystemInstructions?.trim(),
	]
		.filter(Boolean)
		.join('\n\n---\n\n')

	return { customTools, systemInstructions, compiled, strict }
}

/**
 * Convenience: produce an `instructions` object ready to spread into
 * AgentConfig. Keeps callers from having to know the exact shape.
 */
export function executorInstructions(manifest: ToolSetManifest): AgentConfig['instructions'] {
	return { system: buildExecutorSystemPrompt(manifest) }
}
