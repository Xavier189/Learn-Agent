/**
 * Recorder — accumulates the Explorer agent's actions into a ToolSetManifest.
 *
 * Lifecycle:
 *   1. Explorer-mode tools call `recordAtom()` whenever they interact with
 *      the page, capturing locators **before** the DOM changes.
 *   2. `beginMacro()` / `endMacro()` bracket groups of atoms that belong to
 *      one business-semantic macro.
 *   3. `snapshotState(stateName)` marks meaningful page states observed
 *      during exploration. These feed the manifest's `states` enum and can
 *      be referenced by preconditions/expectedEffect.
 *   4. `buildManifest()` freezes the current state and produces a manifest
 *      ready to be validated, serialised, or handed to the Executor.
 */
import {
	type AtomAction,
	type AtomTool,
	type Locator,
	type MacroStep,
	type MacroTool,
	type ToolSetManifest,
	reconcileAtomNames,
} from '@page-agent/toolset'

/**
 * Single recorded interaction, before it's promoted to a named AtomTool.
 * Keeps the element description (for later human review / LLM naming) and
 * a reference to the macro it belongs to, if any.
 */
export interface RecordedAtom {
	/**
	 * Auto-generated unique id — stable within a recording session.
	 * Final atom names are assigned by the explorer agent via annotate.
	 */
	id: string
	action: AtomAction
	locators: Locator[]
	/** The text label / description observed on the element at record time */
	elementText?: string
	params?: Record<string, unknown>
	timestamp: number
	/** id of the macro in progress when this atom was recorded, if any */
	macroId?: string
	/**
	 * Element bounding box at record time, in viewport coordinates.
	 * Used purely for trajectory visualisation in the main-world mask —
	 * deliberately NOT exported to the manifest because the coordinates
	 * lose meaning once the page has scrolled, resized, or laid out
	 * differently on replay.
	 */
	bbox?: { x: number; y: number; width: number; height: number }
	/** If the explorer has annotated this atom, the final values go here */
	annotation?: {
		name?: string
		description?: string
		preconditions?: string[]
		expectedEffect?: string
	}
}

/** In-progress macro accumulator */
interface RecordingMacro {
	id: string
	name: string
	description: string
	paramsSchema?: AtomTool['params']
	preconditions?: string[]
	expectedEffect?: string
	startedAt: number
	atomIds: string[]
	closed: boolean
}

export interface RecorderOptions {
	site: string
	description?: string
}

export class Recorder {
	readonly site: string
	readonly description?: string

	private atoms: RecordedAtom[] = []
	private macros: RecordingMacro[] = []
	private currentMacroId: string | null = null
	private states = new Set<string>()
	private nextAtomId = 1
	private nextMacroId = 1

	constructor(options: RecorderOptions) {
		this.site = options.site
		this.description = options.description
	}

	// ---- Atom recording ----

	recordAtom(input: Omit<RecordedAtom, 'id' | 'timestamp' | 'macroId'>): RecordedAtom {
		const atom: RecordedAtom = {
			id: `atom_${this.nextAtomId++}`,
			timestamp: Date.now(),
			macroId: this.currentMacroId ?? undefined,
			...input,
		}
		this.atoms.push(atom)
		if (this.currentMacroId) {
			const macro = this.macros.find((m) => m.id === this.currentMacroId)
			if (macro) macro.atomIds.push(atom.id)
		}
		return atom
	}

	/**
	 * Attach annotation to the most recently recorded atom. Explorer's
	 * annotate_atom tool calls this right after the action it describes.
	 */
	annotateLatestAtom(annotation: NonNullable<RecordedAtom['annotation']>): RecordedAtom | null {
		const latest = this.atoms[this.atoms.length - 1]
		if (!latest) return null
		latest.annotation = { ...latest.annotation, ...annotation }
		return latest
	}

	// ---- Macro recording ----

	beginMacro(input: {
		name: string
		description: string
		paramsSchema?: AtomTool['params']
		preconditions?: string[]
	}): { macro: RecordingMacro; autoClosedPrevious?: RecordingMacro } {
		// Auto-close any open macro instead of throwing — LLMs frequently
		// forget to call end_macro before starting a new one, and forcing a
		// hard error wastes a whole step. We surface the auto-close in the
		// return value so the tool wrapper can inform the LLM.
		let autoClosedPrevious: RecordingMacro | undefined
		if (this.currentMacroId) {
			const prev = this.macros.find((m) => m.id === this.currentMacroId)
			if (prev) {
				prev.closed = true
				autoClosedPrevious = prev
			}
			this.currentMacroId = null
		}
		const macro: RecordingMacro = {
			id: `macro_${this.nextMacroId++}`,
			name: input.name,
			description: input.description,
			paramsSchema: input.paramsSchema,
			preconditions: input.preconditions,
			startedAt: Date.now(),
			atomIds: [],
			closed: false,
		}
		this.macros.push(macro)
		this.currentMacroId = macro.id
		return { macro, autoClosedPrevious }
	}

	endMacro(expectedEffect?: string): RecordingMacro {
		if (!this.currentMacroId) {
			throw new Error('No macro is currently being recorded')
		}
		const macro = this.macros.find((m) => m.id === this.currentMacroId)
		if (!macro) throw new Error('Internal: current macro not found')
		macro.closed = true
		macro.expectedEffect = expectedEffect
		this.currentMacroId = null
		return macro
	}

	currentMacro(): RecordingMacro | null {
		if (!this.currentMacroId) return null
		return this.macros.find((m) => m.id === this.currentMacroId) ?? null
	}

	// ---- State snapshots ----

	snapshotState(stateName: string): void {
		this.states.add(stateName)
	}

	// ---- Export ----

	/**
	 * Build a ToolSetManifest from the recorded interactions.
	 *
	 * Atoms without an explicit annotation get a provisional name derived
	 * from their action + element text. The explorer agent (or a human)
	 * should refine these before publishing.
	 *
	 * Duplicate atom names are reconciled via the shared `reconcileAtomNames`
	 * so the manifest always passes `parseManifest`'s uniqueness check. Two
	 * recordings with the same name:
	 *   - same locator signature → collapsed into a single atom (the agent
	 *     re-annotated the same button; we keep one tool)
	 *   - different locators → suffixed `_2`, `_3`, … so each physical
	 *     element retains its own entry. Macro steps are rewritten to
	 *     reference the surviving / suffixed names.
	 */
	buildManifest(version = '0.1.0'): ToolSetManifest {
		const inputs = this.atoms.map((a, idx) => {
			const fallbackName = provisionalAtomName(a, idx)
			const tool: AtomTool = {
				name: a.annotation?.name ?? fallbackName,
				description:
					a.annotation?.description ??
					`${a.action} element${a.elementText ? ` "${a.elementText}"` : ''}`,
				action: a.action,
				locators: a.locators,
				params: a.params ? inferParamsSchema(a.params) : undefined,
				preconditions: a.annotation?.preconditions,
				expectedEffect: a.annotation?.expectedEffect,
			}
			return { id: a.id, tool }
		})

		// Provisional macros where each step references an atom by its
		// recorded id. `reconcileAtomNames` will rewrite those ids to the
		// final atom names (post collapse / suffix).
		const provisionalMacros: MacroTool[] = this.macros
			.filter((m) => m.closed && m.atomIds.length > 0)
			.map((m) => ({
				name: m.name,
				description: m.description,
				params: m.paramsSchema,
				steps: m.atomIds.map((id): MacroStep => ({ kind: 'atom', atom: id })),
				preconditions: m.preconditions,
				expectedEffect: m.expectedEffect,
			}))

		const reconciled = reconcileAtomNames(inputs, provisionalMacros)

		return {
			site: this.site,
			version,
			description: this.description,
			states: Array.from(this.states),
			atoms: reconciled.atoms,
			macros: reconciled.macros,
			createdAt: new Date().toISOString(),
		}
	}

	/** Raw recorded atoms — useful for debugging / replay */
	getAtoms(): RecordedAtom[] {
		return this.atoms.slice()
	}
}

/**
 * Derive a readable provisional name for an atom when the explorer hasn't
 * supplied one. Not guaranteed unique across the final manifest — the
 * recorder appends an index suffix to disambiguate.
 */
function provisionalAtomName(atom: RecordedAtom, idx: number): string {
	const base = atom.elementText
		? atom.elementText
				.toLowerCase()
				.replace(/[^a-z0-9]+/g, '_')
				.replace(/^_+|_+$/g, '')
				.slice(0, 32)
		: 'element'
	const verb = atom.action
	const safeBase = base || 'element'
	return `${verb}_${safeBase}_${idx}`
}

/**
 * Very small JSON-Schema inference from a concrete param sample. Used only
 * as a default — explorer annotations can (and should) override with a
 * properly-typed schema.
 */
function inferParamsSchema(sample: Record<string, unknown>): {
	type: 'object'
	properties: Record<string, unknown>
	required?: string[]
} {
	const properties: Record<string, unknown> = {}
	for (const [k, v] of Object.entries(sample)) {
		properties[k] = { type: jsonType(v) }
	}
	return {
		type: 'object',
		properties,
		required: Object.keys(sample),
	}
}

function jsonType(v: unknown): string {
	if (v === null) return 'null'
	if (Array.isArray(v)) return 'array'
	return typeof v
}
