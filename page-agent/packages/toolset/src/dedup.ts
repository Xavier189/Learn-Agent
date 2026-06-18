/**
 * dedup — reconcile atom-name collisions inside a manifest-shaped payload.
 *
 * `parseManifest` enforces that atom and macro names are unique across the
 * whole manifest. Two production paths can produce duplicates and both must
 * land here before validation:
 *
 *   1. The explorer Recorder, when the agent annotates two clicks with the
 *      same name (e.g. clicking the same dial button in two macros).
 *   2. The skill author flow, when the LLM rewrites atom names and happens
 *      to pick a string that already exists in the manifest.
 *
 * Reconciliation rule:
 *   - same name + same locator signature → collapse into one atom (it's the
 *     same physical element being re-annotated, not a new tool).
 *   - same name + different locators → suffix `_2`, `_3`, … so each physical
 *     element keeps its own entry.
 *
 * Macro steps that referenced a renamed/collapsed atom are rewritten so the
 * returned manifest is internally consistent — `parseManifest` will accept
 * it.
 *
 * The function is a pure transformation; the caller decides where the input
 * comes from. The Recorder feeds it the provisional `AtomTool[]` it builds
 * from `RecordedAtom[]` plus a stable id per recording; the author flow can
 * synthesise ids from array positions.
 */
import type { AtomTool, MacroStep, MacroTool } from './manifest'

export interface ReconcileInput {
	/** Stable, caller-defined id for this atom (used to map macro steps). */
	id: string
	tool: AtomTool
}

export interface ReconcileResult {
	atoms: AtomTool[]
	macros: MacroTool[]
	/** Map original input id → final atom name (post collapse / suffix). */
	idToFinalName: Map<string, string>
}

/**
 * Resolve duplicate atom names and rewrite macro step references accordingly.
 *
 * Macro→macro step references (`kind: 'macro'`) are passed through unchanged;
 * macro names are not deduplicated here because the caller (Recorder) builds
 * macros from a separate accumulator that already enforces uniqueness, and
 * the author flow validates macro names against the existing set before
 * applying overrides.
 */
export function reconcileAtomNames(inputs: ReconcileInput[], macros: MacroTool[]): ReconcileResult {
	const finalAtomsByName = new Map<string, AtomTool>()
	const usedNames = new Set<string>()
	const macroNames = new Set(macros.map((m) => m.name))
	const idToFinalName = new Map<string, string>()

	for (const { id, tool } of inputs) {
		const requested = tool.name
		const sig = locatorSignature(tool.locators)

		const existing = finalAtomsByName.get(requested)
		if (existing && locatorSignature(existing.locators) === sig) {
			// Same name, same physical element — keep the existing atom and
			// route this id at it.
			idToFinalName.set(id, requested)
			continue
		}

		let finalName = requested
		if (existing || usedNames.has(requested) || macroNames.has(requested)) {
			let suffix = 2
			while (usedNames.has(`${requested}_${suffix}`) || macroNames.has(`${requested}_${suffix}`)) {
				suffix += 1
			}
			finalName = `${requested}_${suffix}`
		}

		const finalTool: AtomTool = { ...tool, name: finalName }
		finalAtomsByName.set(finalName, finalTool)
		usedNames.add(finalName)
		idToFinalName.set(id, finalName)
	}

	const rewrittenMacros: MacroTool[] = macros.map((macro) => ({
		...macro,
		steps: macro.steps.map((step) => rewriteStep(step, idToFinalName, finalAtomsByName)),
	}))

	return {
		atoms: Array.from(finalAtomsByName.values()),
		macros: rewrittenMacros,
		idToFinalName,
	}
}

/**
 * Normalised string used to detect when two atoms point at the same physical
 * element. Locator order matters (the executor tries them in order) so we
 * keep the array intact instead of sorting.
 */
function locatorSignature(locators: AtomTool['locators']): string {
	return JSON.stringify(locators)
}

/**
 * Rewrite an atom-step reference.
 *
 * Macro steps reference atoms by name. After reconciliation, an atom name in
 * a macro step might be:
 *   - already canonical (still present in `finalAtomsByName`) — keep as is.
 *   - mapped via `idToFinalName` when the caller used ids matching atom names
 *     (the author flow does this) — apply the rename.
 *   - dangling — leave alone; `parseManifest` will surface it as a reference
 *     error rather than us silently dropping the step.
 */
function rewriteStep(
	step: MacroStep,
	idToFinalName: Map<string, string>,
	finalAtomsByName: Map<string, AtomTool>
): MacroStep {
	if (step.kind !== 'atom') return step
	if (finalAtomsByName.has(step.atom)) return step
	const remapped = idToFinalName.get(step.atom)
	if (remapped) return { kind: 'atom', atom: remapped }
	return step
}
