/**
 * Explorer-mode tools.
 *
 * These tools override PageAgent's built-in click/input/select so that every
 * DOM interaction is captured with stable locators BEFORE the DOM mutates.
 * Meta-tools let the LLM structure raw interactions into named macros and
 * annotate them for later consumption.
 */
import { type PageAgentTool, tool } from '@page-agent/core'
import type { PageAgentCore } from '@page-agent/core'
import type { Locator } from '@page-agent/toolset'
import * as z from 'zod/v4'

import type { Recorder } from './recorder'

/**
 * Build a full set of customTools that replace the action tools and add
 * exploration meta-tools. Pass the result to PageAgent's `customTools` config.
 */
export function buildExplorerTools(recorder: Recorder): Record<string, PageAgentTool | null> {
	return {
		// ---- Override action tools to capture locators ----
		click_element_by_index: tool({
			description:
				'Click element by index. Recording mode: the element and its stable locators will be captured.',
			inputSchema: z.object({
				index: z.int().min(0),
			}),
			execute: async function (this: PageAgentCore, input) {
				const locators = await safeGetLocators(this, input.index)
				const bbox = await safeGetBoundingBox(this, input.index)
				const elemText = getElementText(this, input.index)
				const result = await this.pageController.clickElement(input.index)
				if (result.success && locators.length > 0) {
					recorder.recordAtom({
						action: 'click',
						locators,
						elementText: elemText,
						bbox: bbox ?? undefined,
					})
				}
				return result.message
			},
		}),
		input_text: tool({
			description:
				'Click and type text into an interactive input element. Recording mode: the element and its stable locators will be captured.',
			inputSchema: z.object({
				index: z.int().min(0),
				text: z.string(),
			}),
			execute: async function (this: PageAgentCore, input) {
				const locators = await safeGetLocators(this, input.index)
				const bbox = await safeGetBoundingBox(this, input.index)
				const elemText = getElementText(this, input.index)
				const result = await this.pageController.inputText(input.index, input.text)
				if (result.success && locators.length > 0) {
					recorder.recordAtom({
						action: 'input',
						locators,
						elementText: elemText,
						params: { text: input.text },
						bbox: bbox ?? undefined,
					})
				}
				return result.message
			},
		}),
		select_dropdown_option: tool({
			description:
				'Select dropdown option by the text of the option. Recording mode: the element and its stable locators will be captured.',
			inputSchema: z.object({
				index: z.int().min(0),
				text: z.string(),
			}),
			execute: async function (this: PageAgentCore, input) {
				const locators = await safeGetLocators(this, input.index)
				const bbox = await safeGetBoundingBox(this, input.index)
				const elemText = getElementText(this, input.index)
				const result = await this.pageController.selectOption(input.index, input.text)
				if (result.success && locators.length > 0) {
					recorder.recordAtom({
						action: 'select',
						locators,
						elementText: elemText,
						params: { text: input.text },
						bbox: bbox ?? undefined,
					})
				}
				return result.message
			},
		}),

		// ---- Exploration meta-tools ----
		begin_macro: tool({
			description:
				'Start recording a business-semantic macro. Every subsequent click/input/select before end_macro belongs to this macro. Use before starting a meaningful flow like "dial_customer". If a previous macro is still open, it will be auto-closed and you will be told.',
			inputSchema: z.object({
				name: z.string().regex(/^[a-z][a-z0-9_]*$/, 'snake_case, e.g. dial_customer'),
				description: z.string(),
				preconditions: z.array(z.string()).optional(),
			}),
			execute: async function (_input) {
				try {
					const { macro, autoClosedPrevious } = recorder.beginMacro(_input)
					const lines = [
						`✅ Started recording macro "${macro.name}".`,
						`All actions until end_macro will be grouped under this macro.`,
					]
					if (autoClosedPrevious) {
						lines.push(
							`⚠️ Previous macro "${autoClosedPrevious.name}" (${autoClosedPrevious.atomIds.length} step(s)) was auto-closed because you started a new one without calling end_macro. Its recorded steps are preserved under that name.`
						)
					}
					return lines.join('\n')
				} catch (err) {
					return `❌ Failed to begin macro: ${err instanceof Error ? err.message : String(err)}`
				}
			},
		}),
		end_macro: tool({
			description:
				'Finish recording the current macro. Provide an expectedEffect describing the observable outcome (e.g. "state -> calling"). Safe to call when no macro is open — returns a no-op message.',
			inputSchema: z.object({
				expectedEffect: z.string().optional(),
			}),
			execute: async function (input) {
				try {
					const macro = recorder.endMacro(input.expectedEffect)
					return `✅ Finished macro "${macro.name}" with ${macro.atomIds.length} step(s).`
				} catch (err) {
					return `⚠️ end_macro had nothing to close: ${err instanceof Error ? err.message : String(err)}. Continue with begin_macro for the next flow.`
				}
			},
		}),
		annotate_atom: tool({
			description:
				'Attach human-readable metadata to the most recently recorded atom (click/input/select). Use right after performing the interaction to name it, describe it, and declare its preconditions / expectedEffect.',
			inputSchema: z.object({
				name: z
					.string()
					.regex(/^[a-z][a-z0-9_]*$/, 'snake_case, e.g. click_dial_button')
					.optional(),
				description: z.string().optional(),
				preconditions: z.array(z.string()).optional(),
				expectedEffect: z.string().optional(),
			}),
			execute: async function (input) {
				try {
					const atom = recorder.annotateLatestAtom(input)
					if (!atom) return '⚠️ No atom to annotate — record an interaction first.'
					return `✅ Annotated atom ${atom.id}${atom.annotation?.name ? ` as "${atom.annotation.name}"` : ''}.`
				} catch (err) {
					return `❌ Failed to annotate atom: ${err instanceof Error ? err.message : String(err)}`
				}
			},
		}),
		snapshot_state: tool({
			description:
				'Declare that the page has reached a named state (e.g. "customer_detail_loaded", "calling"). These states feed the manifest enum and can be referenced by preconditions/expectedEffect.',
			inputSchema: z.object({
				state: z.string().regex(/^[a-z][a-z0-9_]*$/, 'snake_case state name'),
			}),
			execute: async function (input) {
				try {
					recorder.snapshotState(input.state)
					return `✅ Snapshot state "${input.state}".`
				} catch (err) {
					return `❌ Failed to snapshot state: ${err instanceof Error ? err.message : String(err)}`
				}
			},
		}),

		// Ask_user is a first-class tool in learning mode — the prompt
		// actively encourages the agent to lean on the human supervisor
		// rather than guessing through ambiguity.
		ask_user: tool({
			description:
				"Ask the human supervisor for guidance. Use PROACTIVELY whenever you are stuck, the supervisor's intent is ambiguous, an action looks risky/destructive (e.g. real send / real save / real call), an unexpected modal/captcha/login appears, or you want a sanity check before calling done. Asking once is cheaper than recording a wrong macro and pruning it later.",
			inputSchema: z.object({
				question: z.string(),
			}),
			execute: async function (this: PageAgentCore, input) {
				if (!this.onAskUser) {
					throw new Error('ask_user tool requires onAskUser callback to be set')
				}
				const answer = await this.onAskUser(input.question)
				return `Supervisor answered: ${answer}`
			},
		}),
	}
}

/** Swallow locator errors — recording should never block actual execution. */
async function safeGetLocators(agent: PageAgentCore, index: number): Promise<Locator[]> {
	try {
		return await agent.pageController.getLocatorsForIndex(index)
	} catch (err) {
		console.warn('[explorer] failed to extract locators', err)
		return []
	}
}

/**
 * Best-effort bbox capture for trajectory visualisation. The recorder treats
 * bbox as optional and the visual layer falls back gracefully, so any failure
 * here is surfaced as a console warning rather than allowed to abort recording.
 */
async function safeGetBoundingBox(
	agent: PageAgentCore,
	index: number
): Promise<{ x: number; y: number; width: number; height: number } | null> {
	try {
		return await agent.pageController.getBoundingBoxForIndex(index)
	} catch (err) {
		console.warn('[explorer] failed to capture bbox', err)
		return null
	}
}

function getElementText(agent: PageAgentCore, index: number): string | undefined {
	// elementTextMap is private — use the best-effort public getter if exposed.
	// PageAgentCore does not currently expose it; fall back to undefined.
	const anyPc = agent.pageController as unknown as {
		elementTextMap?: Map<number, string>
	}
	return anyPc.elementTextMap?.get(index)
}
