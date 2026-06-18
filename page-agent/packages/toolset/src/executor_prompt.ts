/**
 * Executor system prompt — injected as `instructions.system` (or similar)
 * when PageAgent runs in EXECUTION MODE backed by a ToolSetManifest.
 *
 * Two prompt flavours, selected via `strict`:
 *   - assist (default): native DOM tools remain visible. The prompt frames
 *     macros as preferred shortcuts and tells the LLM to fall back to
 *     native tools when no macro fits.
 *   - strict: native DOM tools have been hidden by the host. The prompt
 *     tells the LLM that macros + reveal_atoms are the only ways to touch
 *     the page.
 */
import type { ToolSetManifest } from './manifest'

export interface ExecutorPromptOptions {
	/** Mirrors buildExecutor's `strict`. Changes the wording, not the tools. */
	strict?: boolean
}

const ASSIST_INTRO = `You are operating in EXECUTION MODE with a learned toolset.

You have BOTH:
  • Your usual native DOM tools (click_element_by_index, input_text,
    select_dropdown_option, scroll …) — available everywhere, work on any page.
  • A set of business-semantic MACROS recorded earlier on this site. Each
    macro encodes a multi-step flow with stable locators and known effects.

PREFERENCE:
  • When a macro fits the current step, USE IT. Macros are shorter, more
    reliable, and respect the safety rules baked in at recording time.
  • When no macro fits (unexpected page, recovery, or one-off interaction),
    fall back to the native DOM tools. That's fine — you don't need
    permission to use them.
  • You can also call \`reveal_atoms\` to expose the manifest's locator-bound
    atomic operations. Atoms are stable across page tweaks (xpath/css/anchor
    fallback) so they are a good middle ground when a macro almost fits but
    you need fine control over one step.`

const STRICT_INTRO = `You are operating in EXECUTION MODE (strict).

The host has hidden native DOM tools. Your only paths to the page are:
  • The MACROS listed below — preferred, business-semantic flows.
  • \`reveal_atoms\` — exposes lower-level locator-bound primitives recorded
    in the manifest. Call it when no macro fits and you need fine-grained
    control. Provide a short reason for the audit log.

If neither macros nor revealed atoms can do the job, stop and call
\`ask_user\` instead of guessing. Do not attempt to fabricate DOM operations.`

const SHARED_GUIDELINES = `GUIDELINES:

- Trust the macros. Each one is a recorded business flow with declared
  preconditions and expected effects. If preconditions are not met,
  transition the page first instead of forcing the macro.
- Don't narrate every DOM mutation. Reflect at the macro level: "I just ran
  fill_postcall_form, the page should now be in postcall state."
- For destructive or externally-visible actions (sending messages, real
  payments, real phone calls, irreversible saves), STOP and call
  \`ask_user\` before executing — even when a macro is available.
- If a macro fails or produces an unexpected effect, do NOT retry blindly.
  Either reveal_atoms and recover step-by-step, or ask_user.`

/**
 * Build the Executor system prompt by interpolating manifest summary into the
 * template. The macro list is inlined so the LLM sees their names and
 * descriptions on step 1, without needing to query a tool catalog.
 */
export function buildExecutorSystemPrompt(
	manifest: ToolSetManifest,
	options: ExecutorPromptOptions = {}
): string {
	const intro = options.strict ? STRICT_INTRO : ASSIST_INTRO

	const macroList = manifest.macros.length
		? manifest.macros
				.map((m) => {
					const effect = m.expectedEffect ? ` — ${m.expectedEffect}` : ''
					return `  • ${m.name}: ${m.description}${effect}`
				})
				.join('\n')
		: '  (no macros recorded — only atoms are available via reveal_atoms)'

	const states = manifest.states.length ? manifest.states.join(', ') : '(none declared)'
	const description = manifest.description ? `\nDESCRIPTION: ${manifest.description}` : ''

	const summary = [
		`SITE: ${manifest.site}`,
		`MANIFEST VERSION: ${manifest.version}${description}`,
		`KNOWN STATES: ${states}`,
		'',
		`AVAILABLE MACROS (${manifest.macros.length}):`,
		macroList,
		'',
		`Atoms are HIDDEN by default (${manifest.atoms.length} available). Call \`reveal_atoms\``,
		'with a short reason when you need fine-grained recovery or no macro fits.',
	].join('\n')

	return [intro, SHARED_GUIDELINES, summary].join('\n\n')
}
