/**
 * Skill Author — orchestrates a single LLM call that turns a recorded
 * exploration session into a fully-fledged Skill specification.
 *
 * The flow has three pure-function stages and one async stage:
 *
 *   buildSynthesisTrace(...)        recorder + history → trace
 *   composeSkillWithLLM(trace, deps)  trace → SkillDraft (LLM)
 *   applyDraftToManifest(...)       manifest + draft → patched manifest +
 *                                    SkillExportOptions ready for export
 *
 * Locators are owned by the manifest the caller already has and are never
 * exposed to or rewritten by the LLM.
 */
import type { LLM, Tool } from '@page-agent/llms'
import {
	type AtomTool,
	type MacroStep,
	type MacroTool,
	type ParamsSchema,
	type ToolSetManifest,
	reconcileAtomNames,
} from '@page-agent/toolset'
import * as z from 'zod/v4'

import { SKILL_AUTHOR_SYSTEM_PROMPT, renderTraceAsUserMessage } from './author.prompts'
import type { SynthesisAtomEntry, SynthesisStepEntry, SynthesisTrace } from './author.types'
import type { SkillExportOptions } from './exporter'
import { skillParameterSchema } from './schema'

export type { SynthesisAtomEntry, SynthesisStepEntry, SynthesisTrace } from './author.types'

// ---- Build trace -----------------------------------------------------------

/** Cap on the size of the truncated tool-output snippet sent to the LLM. */
const STEP_OUTPUT_SNIPPET_CHARS = 400

/**
 * Minimal recorded-atom shape `buildSynthesisTrace` needs. Defined here
 * (rather than imported from `@page-agent/explorer`) so this package stays
 * independent of the explorer layer. The caller flattens its
 * `RecordedAtom[]` into this shape.
 */
export interface SynthesisRecordedAtom {
	id: string
	action: SynthesisAtomEntry['action']
	elementText?: string
	paramSample?: Record<string, unknown>
	/** Recorded macro id (`macro_1`, …) — used to look up the macro name. */
	macroId?: string
}

/**
 * Minimal history-event shape `buildSynthesisTrace` consumes. Mirrors the
 * subset of `AgentStepEvent` we actually render — accepting `unknown[]` and
 * filtering at runtime keeps this file decoupled from `@page-agent/core`'s
 * full `HistoricalEvent` union.
 */
export interface SynthesisHistoryStep {
	type?: string
	stepIndex?: number
	reflection?: {
		evaluation_previous_goal?: string
		memory?: string
		next_goal?: string
	}
	action?: {
		name?: string
		input?: unknown
		output?: string
	}
}

export interface BuildSynthesisTraceInput {
	manifest: ToolSetManifest
	rawAtoms: SynthesisRecordedAtom[]
	/** A list of recorded macros so we can map atom.macroId → macro.name. */
	recordedMacros?: { id: string; name: string }[]
	/** Agent history — typically `core.history`, an array of mixed events. */
	history: SynthesisHistoryStep[]
	/** User's task brief (RecordingSetup-serialised markdown). */
	taskBrief: string
}

export function buildSynthesisTrace(input: BuildSynthesisTraceInput): SynthesisTrace {
	const macroNameById = new Map<string, string>()
	for (const m of input.recordedMacros ?? []) macroNameById.set(m.id, m.name)

	const rawAtoms: SynthesisAtomEntry[] = input.manifest.atoms.map((atom, idx) => {
		// Pair each manifest atom with its recorded counterpart by ordinal.
		// Recorder appends to both arrays in the same order, so this is the
		// closest mapping we can get without re-deriving locator-sigs.
		const recorded = input.rawAtoms[idx]
		const macroName = recorded?.macroId ? macroNameById.get(recorded.macroId) : undefined
		return {
			index: idx,
			currentName: atom.name,
			action: atom.action,
			elementText: recorded?.elementText,
			paramSample: recorded?.paramSample,
			macroName,
		}
	})

	const steps: SynthesisStepEntry[] = []
	let nextIdx = 0
	for (const ev of input.history) {
		if (ev?.type !== 'step') continue
		nextIdx += 1
		steps.push({
			index: typeof ev.stepIndex === 'number' ? ev.stepIndex : nextIdx,
			evaluation: ev.reflection?.evaluation_previous_goal?.trim() || undefined,
			memory: ev.reflection?.memory?.trim() || undefined,
			nextGoal: ev.reflection?.next_goal?.trim() || undefined,
			tool: ev.action?.name ?? '<unknown>',
			toolInput: ev.action?.input,
			toolOutputSnippet: truncate(ev.action?.output ?? '', STEP_OUTPUT_SNIPPET_CHARS),
		})
	}

	return {
		manifest: input.manifest,
		rawAtoms,
		steps,
		taskBrief: input.taskBrief,
		site: input.manifest.site,
	}
}

function truncate(s: string, max: number): string {
	if (s.length <= max) return s
	return `${s.slice(0, max)}… [truncated, +${s.length - max} chars]`
}

// ---- SkillDraft schema -----------------------------------------------------

/**
 * JSON-Schema-ish object the LLM may return for an atom's `params`. We
 * reuse the same shape `ToolSetManifest` already accepts so the override
 * can drop straight into the patched manifest without further conversion.
 */
const paramsSchemaForDraft = z
	.object({
		type: z.literal('object'),
		properties: z.record(z.string(), z.any()).default({}),
		required: z.array(z.string()).optional(),
	})
	.optional()

const NAME_PATTERN = /^[a-z][a-z0-9_]*$/

const atomOverrideSchema = z.object({
	index: z.number().int().nonnegative(),
	name: z.string().regex(NAME_PATTERN, 'snake_case').optional(),
	description: z.string().min(1).optional(),
	preconditions: z.array(z.string()).optional(),
	expectedEffect: z.string().optional(),
	paramsSchema: paramsSchemaForDraft,
})

const macroOverrideSchema = z.object({
	currentName: z.string().min(1),
	name: z.string().regex(NAME_PATTERN, 'snake_case').optional(),
	description: z.string().min(1).optional(),
	preconditions: z.array(z.string()).optional(),
	expectedEffect: z.string().optional(),
})

export const skillDraftSchema = z.object({
	name: z
		.string()
		.regex(/^[a-z][a-z0-9-]{0,63}$/, 'kebab-case identifier')
		.optional(),
	description: z.string().min(1).max(1024),
	body: z.string().min(1),
	businessDomain: z.string().min(1).optional(),
	preconditions: z.array(z.string()).default([]),
	expects: z.array(z.string()).default([]),
	parameters: z.record(z.string(), skillParameterSchema).default({}),
	sitesUrlContains: z.string().min(1).optional(),
	atomOverrides: z.array(atomOverrideSchema).default([]),
	macroOverrides: z.array(macroOverrideSchema).default([]),
})
export type SkillDraft = z.infer<typeof skillDraftSchema>

// ---- LLM invocation --------------------------------------------------------

export interface ComposeSkillDeps {
	llm: LLM
	abortSignal: AbortSignal
}

/**
 * Single-shot LLM call that returns a validated `SkillDraft`. We expose the
 * draft via a `submit_skill` tool because the LLM client only supports
 * structured output through tool calls — `toolChoiceName` forces the model
 * to invoke that tool and only that tool.
 */
export async function composeSkillWithLLM(
	trace: SynthesisTrace,
	deps: ComposeSkillDeps
): Promise<SkillDraft> {
	const submitTool: Tool<SkillDraft, SkillDraft> = {
		description:
			'Submit the composed skill specification. Call this tool exactly once with the full SkillDraft payload.',
		inputSchema: skillDraftSchema,
		execute: async (args) => args,
	}

	const result = await deps.llm.invoke(
		[
			{ role: 'system', content: SKILL_AUTHOR_SYSTEM_PROMPT },
			{ role: 'user', content: renderTraceAsUserMessage(trace) },
		],
		{ submit_skill: submitTool },
		deps.abortSignal,
		{ toolChoiceName: 'submit_skill' }
	)

	return result.toolResult as SkillDraft
}

// ---- Apply draft to manifest -----------------------------------------------

export interface ApplyDraftOptions {
	/** Defaults to a slug derived from `manifest.site`. */
	skillName?: string
	/** ISO datetime; defaults to now. */
	recordedAt?: string
}

export interface AppliedDraft {
	patchedManifest: ToolSetManifest
	exportOptions: SkillExportOptions
}

/**
 * Merge the LLM's draft back into the manifest and produce ready-to-export
 * options. Locators are never touched — the LLM never saw them.
 *
 * Order of operations:
 *   1. Clone the manifest (defensive — caller may keep using the original).
 *   2. Apply atom overrides by index. Build an old-name → requested-name map
 *      so we can rewrite every macro step that references atoms.
 *   3. Apply macro overrides by current name. Build an old-name →
 *      requested-name map for inter-macro references too.
 *   4. Run `reconcileAtomNames` again — the LLM may have introduced
 *      collisions (two atoms renamed to the same string, or an atom
 *      renamed to clash with a macro). Reconciliation collapses identical-
 *      locator atoms and suffixes the rest, rewriting macro steps.
 *   5. Compose `SkillExportOptions` from the draft's frontmatter fields.
 */
export function applyDraftToManifest(
	manifest: ToolSetManifest,
	draft: SkillDraft,
	options: ApplyDraftOptions = {}
): AppliedDraft {
	const cloned: ToolSetManifest = structuredClone(manifest)

	// 1. Atom overrides by index — apply in place, building a rename map.
	const atomRename = new Map<string, string>()
	for (const ov of draft.atomOverrides) {
		const target = cloned.atoms[ov.index]
		if (!target) continue
		const before = target.name
		if (ov.name && ov.name !== target.name) {
			target.name = ov.name
			atomRename.set(before, ov.name)
		}
		if (ov.description !== undefined) target.description = ov.description
		if (ov.preconditions !== undefined) target.preconditions = ov.preconditions
		if (ov.expectedEffect !== undefined) target.expectedEffect = ov.expectedEffect
		if (ov.paramsSchema !== undefined) target.params = ov.paramsSchema as ParamsSchema
	}

	// 2. Macro overrides by current name — apply in place, building macro
	//    rename map. Macros are matched by their *current* name (i.e. the
	//    name in `manifest.macros` before any author edits) because that's
	//    the handle the LLM saw in the trace.
	const macroRename = new Map<string, string>()
	for (const ov of draft.macroOverrides) {
		const target = cloned.macros.find((m) => m.name === ov.currentName)
		if (!target) continue
		const before = target.name
		if (ov.name && ov.name !== target.name) {
			target.name = ov.name
			macroRename.set(before, ov.name)
		}
		if (ov.description !== undefined) target.description = ov.description
		if (ov.preconditions !== undefined) target.preconditions = ov.preconditions
		if (ov.expectedEffect !== undefined) target.expectedEffect = ov.expectedEffect
	}

	// 3. Rewrite macro step references for the renames we just applied. The
	//    subsequent `reconcileAtomNames` pass handles further rewrites
	//    (atom suffixes from collision resolution).
	for (const macro of cloned.macros) {
		macro.steps = macro.steps.map((step): MacroStep => {
			if (step.kind === 'atom') {
				const remapped = atomRename.get(step.atom)
				return remapped ? { ...step, atom: remapped } : step
			}
			const remapped = macroRename.get(step.macro)
			return remapped ? { ...step, macro: remapped } : step
		})
	}

	// 4. Reconcile any new atom-name collisions the LLM may have introduced
	//    (two indices renamed to the same string, or an atom name clashing
	//    with a macro name). Use each atom's *new* name as the stable id so
	//    macro step references remain meaningful after rewriting.
	const reconciled = reconcileAtomNames(
		cloned.atoms.map((tool) => ({ id: tool.name, tool })),
		cloned.macros
	)
	cloned.atoms = reconciled.atoms
	cloned.macros = reconciled.macros

	// 5. Reconcile macro-name collisions. reconcileAtomNames handles atom
	//    dedup, but macro-vs-macro duplicates are not covered there. Resolve
	//    them here so validateReferences passes downstream.
	const usedNames = new Set(cloned.atoms.map((a) => a.name))
	const macroRenameMap = new Map<string, string>()
	for (const macro of cloned.macros) {
		let finalName = macro.name
		if (usedNames.has(finalName)) {
			let suffix = 2
			while (usedNames.has(`${finalName}_${suffix}`)) {
				suffix++
			}
			finalName = `${finalName}_${suffix}`
			macroRenameMap.set(macro.name, finalName)
			macro.name = finalName
		}
		usedNames.add(finalName)
	}
	// Rewrite macro→macro step references affected by renames.
	if (macroRenameMap.size > 0) {
		for (const macro of cloned.macros) {
			macro.steps = macro.steps.map((step): MacroStep => {
				if (step.kind !== 'macro') return step
				const remapped = macroRenameMap.get(step.macro)
				return remapped ? { ...step, macro: remapped } : step
			})
		}
	}

	const patchedManifest: ToolSetManifest = {
		...cloned,
		atoms: cloned.atoms,
		macros: cloned.macros,
	}

	// 6. Compose export options.
	const skillName = options.skillName ?? draft.name ?? slugify(manifest.site) ?? 'recorded-skill'
	const exportOptions: SkillExportOptions = {
		name: skillName,
		description: draft.description,
		body: draft.body,
		businessDomain: draft.businessDomain,
		preconditions: draft.preconditions,
		expects: draft.expects,
		parameters: draft.parameters,
		sitesUrlContains: draft.sitesUrlContains,
		provenanceSource: 'agent-explored',
		recordedAt: options.recordedAt,
		selfVerified: false,
	}

	return { patchedManifest, exportOptions }
}

function slugify(input: string): string | undefined {
	const out = input
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, '-')
		.replace(/^-+|-+$/g, '')
		.slice(0, 50)
	return out.length > 0 ? out : undefined
}

// Re-export so consumers can introspect the un-applied draft if needed.
export { SKILL_AUTHOR_SYSTEM_PROMPT, renderTraceAsUserMessage }

// Re-export AtomTool / MacroTool so the author API surface is self-contained
// for callers who only depend on `@page-agent/skills`.
export type { AtomTool, MacroTool }
