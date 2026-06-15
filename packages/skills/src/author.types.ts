/**
 * Types for the Skill Author flow.
 *
 * Kept in a dedicated file so `author.prompts.ts` (which renders user
 * messages from a trace) and `author.ts` (which orchestrates the LLM call
 * and applies the returned draft) can share the same shape without a cycle.
 */
import type { AtomAction, ToolSetManifest } from '@page-agent/toolset'

/**
 * A single recorded interaction reduced to the fields the author LLM
 * actually needs. The locators are deliberately omitted — the author must
 * not see, reason about, or rewrite them.
 */
export interface SynthesisAtomEntry {
	/** Position in `manifest.atoms`. The author references this number. */
	index: number
	/** Current (possibly auto-generated) atom name. */
	currentName: string
	action: AtomAction
	elementText?: string
	paramSample?: Record<string, unknown>
	/** Name of the macro this atom belongs to, if any. */
	macroName?: string
}

/**
 * A trimmed-down agent step, suitable for inclusion in the author prompt.
 * `toolOutputSnippet` is pre-truncated by the caller to bound prompt size.
 */
export interface SynthesisStepEntry {
	index: number
	evaluation?: string
	memory?: string
	nextGoal?: string
	tool: string
	toolInput: unknown
	toolOutputSnippet: string
}

/**
 * The complete payload handed to the author LLM. Everything in here is
 * derived deterministically from the recorder + agent history — no LLM
 * call has happened yet at this point.
 */
export interface SynthesisTrace {
	/** Manifest as produced by `Recorder.buildManifest()`, post-dedup. */
	manifest: ToolSetManifest
	rawAtoms: SynthesisAtomEntry[]
	steps: SynthesisStepEntry[]
	/** The user's original task brief (RecordingSetup-serialised markdown). */
	taskBrief: string
	/** Convenience copy of `manifest.site` for prompt rendering. */
	site: string
}
