/**
 * Copyright (C) 2025 Alibaba Group Holding Limited
 * All rights reserved.
 *
 * Tool Set Manifest — schema for the artifact produced by the Explorer agent
 * and consumed by the Executor agent.
 *
 * Design goals:
 * - Source of truth is JSON; MCP / OpenAI views are derived downstream.
 * - Two tool tiers support progressive disclosure:
 *   - macros: business-semantic tools (e.g. dial_customer) — always visible
 *   - atoms : single DOM interactions with stable locators — revealed on demand
 * - State enum lets tools declare preconditions and expected effects so the
 *   Executor can plan multi-step flows without re-inferring them from the DOM.
 */
import * as z from 'zod/v4'

// ---- Locators ----

export const locatorSchema = z.discriminatedUnion('type', [
	z.object({
		type: z.literal('xpath'),
		value: z.string(),
		priority: z.number().int().default(1),
	}),
	z.object({
		type: z.literal('css'),
		value: z.string(),
		priority: z.number().int().default(2),
	}),
	z.object({
		type: z.literal('anchor'),
		value: z.object({
			text: z.string().optional(),
			role: z.string().optional(),
			ariaLabel: z.string().optional(),
			tagName: z.string().optional(),
			nearbySelector: z.string().optional(),
		}),
		priority: z.number().int().default(3),
	}),
])
export type Locator = z.infer<typeof locatorSchema>

// ---- Parameter schema (stored as plain JSON Schema, compiled back to zod at runtime) ----

/**
 * We persist parameter shapes as JSON Schema (compatible with OpenAI / MCP
 * tool schemas) rather than serialising zod directly — the former is the
 * lingua franca, the latter is implementation detail.
 */
export const paramsSchema = z
	.object({
		type: z.literal('object'),
		properties: z.record(z.string(), z.any()).default({}),
		required: z.array(z.string()).optional(),
	})
	.optional()
export type ParamsSchema = z.infer<typeof paramsSchema>

// ---- Atom tool ----

export const atomActionSchema = z.enum(['click', 'input', 'select', 'scroll'])
export type AtomAction = z.infer<typeof atomActionSchema>

export const atomToolSchema = z.object({
	name: z.string().regex(/^[a-z][a-z0-9_]*$/, 'snake_case identifier'),
	description: z.string(),
	action: atomActionSchema,
	locators: z.array(locatorSchema).min(1),
	params: paramsSchema,
	preconditions: z.array(z.string()).optional(),
	expectedEffect: z.string().optional(),
	examples: z.array(z.string()).optional(),
})
export type AtomTool = z.infer<typeof atomToolSchema>

// ---- Macro tool ----

/**
 * A macro step is either an atom reference (by name) or a nested macro call.
 * `condition` is a free-form description the runtime can evaluate to decide
 * whether to run the step (e.g. "a confirmation dialog is visible").
 * `bindings` maps the macro's params to the atom/macro call's params so a
 * single flow parameter propagates down the chain.
 */
export const macroStepSchema: z.ZodType<MacroStep> = z.lazy(() =>
	z.discriminatedUnion('kind', [
		z.object({
			kind: z.literal('atom'),
			atom: z.string(),
			condition: z.string().optional(),
			bindings: z.record(z.string(), z.any()).optional(),
		}),
		z.object({
			kind: z.literal('macro'),
			macro: z.string(),
			condition: z.string().optional(),
			bindings: z.record(z.string(), z.any()).optional(),
		}),
	])
)
export type MacroStep =
	| { kind: 'atom'; atom: string; condition?: string; bindings?: Record<string, unknown> }
	| { kind: 'macro'; macro: string; condition?: string; bindings?: Record<string, unknown> }

export const macroToolSchema = z.object({
	name: z.string().regex(/^[a-z][a-z0-9_]*$/, 'snake_case identifier'),
	description: z.string(),
	params: paramsSchema,
	steps: z.array(macroStepSchema).min(1),
	preconditions: z.array(z.string()).optional(),
	expectedEffect: z.string().optional(),
	examples: z.array(z.string()).optional(),
})
export type MacroTool = z.infer<typeof macroToolSchema>

// ---- Manifest root ----

export const toolSetManifestSchema = z.object({
	/** Stable identifier for the site, e.g. "yxka-open.jd.com/outbound-call" */
	site: z.string(),
	/** Semver of the manifest itself — bump on any breaking change */
	version: z.string(),
	/** Free-form description for humans */
	description: z.string().optional(),
	/** Declared state enum referenced by preconditions / expectedEffect */
	states: z.array(z.string()).default([]),
	atoms: z.array(atomToolSchema).default([]),
	macros: z.array(macroToolSchema).default([]),
	/** ISO-8601 timestamp of the last export */
	createdAt: z.string().optional(),
})
export type ToolSetManifest = z.infer<typeof toolSetManifestSchema>

// ---- Validation helpers ----

/**
 * Parse and validate a JSON manifest. Throws on schema violations AND on
 * semantic violations (dangling atom references, duplicate names, etc.)
 * because silent data corruption in this file breaks every downstream agent.
 */
export function parseManifest(data: unknown): ToolSetManifest {
	const manifest = toolSetManifestSchema.parse(data)
	validateReferences(manifest)
	return manifest
}

function validateReferences(manifest: ToolSetManifest): void {
	const atomNames = new Set(manifest.atoms.map((a) => a.name))
	const macroNames = new Set(manifest.macros.map((m) => m.name))

	// Name uniqueness across both tiers
	const allNames = [...manifest.atoms.map((a) => a.name), ...manifest.macros.map((m) => m.name)]
	const seen = new Set<string>()
	for (const n of allNames) {
		if (seen.has(n)) throw new Error(`Duplicate tool name: ${n}`)
		seen.add(n)
	}

	// Macro steps must reference existing atoms/macros
	for (const macro of manifest.macros) {
		for (const step of macro.steps) {
			if (step.kind === 'atom' && !atomNames.has(step.atom)) {
				throw new Error(`Macro "${macro.name}" references unknown atom "${step.atom}"`)
			}
			if (step.kind === 'macro' && !macroNames.has(step.macro)) {
				throw new Error(`Macro "${macro.name}" references unknown macro "${step.macro}"`)
			}
		}
	}

	// preconditions / expectedEffect should reference declared states (warn only)
	const declaredStates = new Set(manifest.states)
	const stateRef = /state\s*[:=]\s*([a-z_][a-z0-9_]*)/gi
	for (const tool of [...manifest.atoms, ...manifest.macros]) {
		for (const s of tool.preconditions ?? []) {
			for (const m of s.matchAll(stateRef)) {
				if (!declaredStates.has(m[1])) {
					console.warn(`[toolset] Tool "${tool.name}" references undeclared state "${m[1]}"`)
				}
			}
		}
	}
}
