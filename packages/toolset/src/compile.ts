/**
 * Copyright (C) 2025 Alibaba Group Holding Limited
 * All rights reserved.
 *
 * Manifest compiler — turns a ToolSetManifest into a live tool set that
 * PageAgentCore can execute.
 *
 * Two tiers of tools are produced:
 *   - Macros: always compiled into PageAgentTool entries.
 *   - Atoms:  not compiled by default. A meta-tool `reveal_atoms` exposes
 *             them on demand. This keeps the default context window lean
 *             while preserving full low-level access for recovery paths.
 *
 * Design notes:
 *   - Param schemas in the manifest are stored as JSON Schema. We convert
 *     them to zod at compile time because PageAgentCore's tool contract
 *     expects zod schemas. Unknown types fall back to `z.any()` — we prefer
 *     an overly-permissive schema over a runtime crash.
 *   - Macros run steps sequentially. A failed step aborts the macro with
 *     a message the LLM can react to. We do not auto-retry; the agent can
 *     decide whether to reveal atoms and try a recovery.
 */
import type { PageAgentCore, PageAgentTool } from '@page-agent/core'
import { tool } from '@page-agent/core'
import * as z from 'zod/v4'

import type { AtomTool, MacroStep, MacroTool, ParamsSchema, ToolSetManifest } from './manifest'

export interface CompileOptions {
	/**
	 * If true, atoms are revealed immediately and the `reveal_atoms` meta-tool
	 * is not installed. Use for debugging / replay tests where you want full
	 * access from step one.
	 */
	revealAtomsUpfront?: boolean
	/**
	 * Maximum macro depth — guards against accidental recursion in bad
	 * manifests. Default: 8.
	 */
	maxMacroDepth?: number
}

export interface CompiledToolset {
	/** Ready-to-merge into PageAgentCoreConfig.customTools */
	tools: Record<string, PageAgentTool>
	/** The manifest this was compiled from (frozen) */
	manifest: ToolSetManifest
}

/**
 * Compile a ToolSetManifest into a live tool set. Returned tools share a
 * single atom-revealed flag — `reveal_atoms` mutates it, and subsequent
 * macro/atom invocations see the updated state.
 */
export function compileManifest(
	manifest: ToolSetManifest,
	options: CompileOptions = {}
): CompiledToolset {
	const maxMacroDepth = options.maxMacroDepth ?? 8

	// Index by name for lookup during macro execution
	const atomIndex = new Map<string, AtomTool>()
	for (const atom of manifest.atoms) atomIndex.set(atom.name, atom)
	const macroIndex = new Map<string, MacroTool>()
	for (const macro of manifest.macros) macroIndex.set(macro.name, macro)

	/**
	 * Mutable gate for atom visibility. Initialised true when options ask for
	 * upfront reveal; otherwise flipped by `reveal_atoms`.
	 */
	const state = {
		atomsRevealed: !!options.revealAtomsUpfront,
	}

	const tools: Record<string, PageAgentTool> = {}

	// --- Compile macros (always visible) ---
	for (const macro of manifest.macros) {
		tools[macro.name] = compileMacro(macro, atomIndex, macroIndex, maxMacroDepth)
	}

	// --- Compile atoms (gated by reveal when not upfront) ---
	for (const atom of manifest.atoms) {
		tools[atom.name] = compileAtom(atom, () => {
			if (!state.atomsRevealed) {
				throw new Error(
					`Atom "${atom.name}" is hidden. Call \`reveal_atoms\` first to use low-level atoms, or prefer an appropriate macro.`
				)
			}
		})
	}

	// --- reveal_atoms meta-tool (only when not upfront) ---
	if (!options.revealAtomsUpfront) {
		tools.reveal_atoms = tool({
			description: [
				'Reveal low-level atomic tools (click/input/select by stable locators).',
				'Call this when no macro fits the task, or when a macro failed and you need to recover.',
				`Available atoms (${manifest.atoms.length}): ${manifest.atoms
					.map((a) => a.name)
					.join(', ')}`,
			].join(' '),
			inputSchema: z.object({
				reason: z
					.string()
					.describe(
						'Short reason why atoms are needed — helps audit logs distinguish recovery from exploration.'
					),
			}),
			execute: async function (input) {
				state.atomsRevealed = true
				return `✅ Revealed ${manifest.atoms.length} atom(s). Reason: ${input.reason}`
			},
		})
	}

	return { tools, manifest }
}

// ---- Atom compilation ----

function compileAtom(atom: AtomTool, guard: () => void): PageAgentTool {
	const inputSchema = paramsToZod(atom.params)

	return tool({
		description: buildAtomDescription(atom),
		inputSchema,
		execute: async function (this: PageAgentCore, input: Record<string, unknown>) {
			guard()
			return executeAtom(this, atom, input)
		},
	}) as PageAgentTool
}

async function executeAtom(
	agent: PageAgentCore,
	atom: AtomTool,
	input: Record<string, unknown>
): Promise<string> {
	const pc = agent.pageController

	switch (atom.action) {
		case 'click': {
			const result = await pc.clickByLocators(atom.locators)
			return result.message
		}
		case 'input': {
			const text = requireString(input, 'text', atom.name)
			const result = await pc.inputTextByLocators(atom.locators, text)
			return result.message
		}
		case 'select': {
			const text = requireString(input, 'text', atom.name)
			const result = await pc.selectOptionByLocators(atom.locators, text)
			return result.message
		}
		case 'scroll': {
			// Scroll is a page-level action; we don't require a resolved element.
			// If locators are present, we try to scroll into view first.
			// Note: in remote (extension) mode, findElementByLocators may return
			// a non-Element payload — we guard with instanceof before using it.
			const match = await pc.findElementByLocators(atom.locators)
			if (match && match.element instanceof Element) {
				match.element.scrollIntoView({ behavior: 'smooth', block: 'center' })
				return `✅ Scrolled element "${atom.name}" into view.`
			}
			return `⚠️ Atom "${atom.name}": no element matched; nothing to scroll.`
		}
	}
}

function buildAtomDescription(atom: AtomTool): string {
	const parts: string[] = [atom.description]
	if (atom.preconditions?.length) {
		parts.push(`Preconditions: ${atom.preconditions.join('; ')}.`)
	}
	if (atom.expectedEffect) {
		parts.push(`Effect: ${atom.expectedEffect}.`)
	}
	return parts.join(' ')
}

// ---- Macro compilation ----

function compileMacro(
	macro: MacroTool,
	atomIndex: Map<string, AtomTool>,
	macroIndex: Map<string, MacroTool>,
	maxDepth: number
): PageAgentTool {
	const inputSchema = paramsToZod(macro.params)

	return tool({
		description: buildMacroDescription(macro),
		inputSchema,
		execute: async function (this: PageAgentCore, input: Record<string, unknown>) {
			return runMacro(this, macro, input, atomIndex, macroIndex, maxDepth, 0)
		},
	}) as PageAgentTool
}

async function runMacro(
	agent: PageAgentCore,
	macro: MacroTool,
	input: Record<string, unknown>,
	atomIndex: Map<string, AtomTool>,
	macroIndex: Map<string, MacroTool>,
	maxDepth: number,
	depth: number
): Promise<string> {
	if (depth >= maxDepth) {
		throw new Error(
			`Macro depth exceeded (${maxDepth}) while running "${macro.name}". Check for recursion in the manifest.`
		)
	}

	const outputs: string[] = [`▶ ${macro.name}`]

	for (let i = 0; i < macro.steps.length; i++) {
		const step = macro.steps[i]

		if (step.condition) {
			// Conditions are free-form hints. Without an LLM call we cannot
			// evaluate them here, so we log and proceed — the executing agent
			// will observe the state transitions via getBrowserState().
			outputs.push(`  [step ${i + 1}] condition="${step.condition}" (not auto-evaluated)`)
		}

		const stepInput = resolveBindings(step.bindings, input)

		try {
			if (step.kind === 'atom') {
				const atom = atomIndex.get(step.atom)
				if (!atom) throw new Error(`Unknown atom "${step.atom}"`)
				const out = await executeAtom(agent, atom, stepInput)
				outputs.push(`  [step ${i + 1}] ${step.atom}: ${out}`)
			} else {
				const nested = macroIndex.get(step.macro)
				if (!nested) throw new Error(`Unknown macro "${step.macro}"`)
				const out = await runMacro(
					agent,
					nested,
					stepInput,
					atomIndex,
					macroIndex,
					maxDepth,
					depth + 1
				)
				outputs.push(`  [step ${i + 1}] ${step.macro}:\n${indent(out)}`)
			}
		} catch (err) {
			outputs.push(`  [step ${i + 1}] ❌ failed: ${err}`)
			outputs.push(`▲ Macro "${macro.name}" aborted.`)
			return outputs.join('\n')
		}
	}

	outputs.push(`▲ Macro "${macro.name}" completed.`)
	return outputs.join('\n')
}

function buildMacroDescription(macro: MacroTool): string {
	const parts: string[] = [macro.description]
	if (macro.preconditions?.length) {
		parts.push(`Preconditions: ${macro.preconditions.join('; ')}.`)
	}
	if (macro.expectedEffect) {
		parts.push(`Effect: ${macro.expectedEffect}.`)
	}
	return parts.join(' ')
}

// ---- Helpers ----

/**
 * Resolve a step's bindings against the enclosing macro's input. A binding
 * value that looks like `$paramName` is replaced with `input.paramName`;
 * anything else is treated as a literal.
 */
function resolveBindings(
	bindings: Record<string, unknown> | undefined,
	input: Record<string, unknown>
): Record<string, unknown> {
	if (!bindings) return input
	const resolved: Record<string, unknown> = {}
	for (const [k, v] of Object.entries(bindings)) {
		if (typeof v === 'string' && v.startsWith('$')) {
			const key = v.slice(1)
			resolved[k] = input[key]
		} else {
			resolved[k] = v
		}
	}
	return resolved
}

function requireString(input: Record<string, unknown>, key: string, atomName: string): string {
	const v = input[key]
	if (typeof v !== 'string') {
		throw new Error(`Atom "${atomName}" requires string param "${key}" but got ${typeof v}.`)
	}
	return v
}

/**
 * Convert a JSON-Schema object (as stored in the manifest) to a zod object
 * schema. Defensive: unknown property shapes fall back to `z.any()` so a
 * slightly-off manifest still runs.
 */
function paramsToZod(params: ParamsSchema | undefined): z.ZodObject<z.ZodRawShape> {
	if (!params || !params.properties) return z.object({})

	const shape: Record<string, z.ZodType> = {}
	const required = new Set(params.required ?? [])

	for (const [key, propRaw] of Object.entries(params.properties)) {
		const prop = propRaw as { type?: string; description?: string; enum?: unknown[] }
		let field: z.ZodType = z.any()

		switch (prop.type) {
			case 'string':
				field = prop.enum ? z.enum(prop.enum as [string, ...string[]]) : z.string()
				break
			case 'number':
				field = z.number()
				break
			case 'integer':
				field = z.number().int()
				break
			case 'boolean':
				field = z.boolean()
				break
			case 'array':
				field = z.array(z.any())
				break
			case 'object':
				field = z.record(z.string(), z.any())
				break
		}

		if (prop.description) {
			field = field.describe(prop.description)
		}

		if (!required.has(key)) {
			field = field.optional()
		}

		shape[key] = field
	}

	return z.object(shape)
}

function indent(s: string): string {
	return s
		.split('\n')
		.map((l) => `    ${l}`)
		.join('\n')
}

// Re-export step type for consumers who want to inspect bindings
export type { MacroStep }
