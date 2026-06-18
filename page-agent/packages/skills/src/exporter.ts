/**
 * exporter — turn a recorded `ToolSetManifest` into a Phase 1 Skill ZIP.
 *
 * The Explorer mode produces `ToolSetManifest` JSON; the rest of the system
 * has moved to the SKILL.md + atoms.json bundle format. This exporter bridges
 * the two so a learning session can be saved straight into the format the
 * uploader expects (and the format customers will receive when sharing
 * recorded skills).
 *
 * Output layout:
 *
 *   <slug>/
 *   ├── SKILL.md          frontmatter + Markdown body
 *   └── atoms.json        atoms / macros / states (subset of manifest)
 *
 * The wrapping folder makes the ZIP self-contained when extracted; the parser
 * accepts both layouts (root or single top-level folder).
 */
import type { ToolSetManifest } from '@page-agent/toolset'
import { strToU8, zipSync } from 'fflate'

import {
	type SkillFrontmatter,
	type SkillParameter,
	type SkillProvenance,
	skillFrontmatterSchema,
} from './schema'

export interface SkillExportOptions {
	/**
	 * Override the skill name. Defaults to a kebab-case slug derived from
	 * `manifest.site`. Must satisfy the SKILL frontmatter `name` regex
	 * (lowercase, kebab-case, ≤ 64 chars).
	 */
	name?: string
	/**
	 * Override the skill description. Defaults to `manifest.description`, or
	 * a stub when the manifest has none.
	 */
	description?: string
	/** Override the version stamped into both frontmatter and the ZIP filename. */
	version?: string
	/**
	 * Optional hand-written Markdown body. When omitted, we emit a structured
	 * stub listing macros and known states so the user has a starting point
	 * rather than an empty file.
	 */
	body?: string
	/** Override the provenance.source. Defaults to `'agent-explored'`. */
	provenanceSource?: SkillProvenance['source']
	/** Override the provenance.recordedAt. Defaults to `new Date().toISOString()`. */
	recordedAt?: string
	/** Mark the skill as self-verified at export time. Defaults to false. */
	selfVerified?: boolean
	/**
	 * Optional business-domain tag for downstream routing / grouping. When
	 * omitted, the field is left off the frontmatter (current behaviour).
	 */
	businessDomain?: string
	/**
	 * Skill-level preconditions (human-readable assertions about the page state
	 * the runtime expects). Defaults to `[]`.
	 */
	preconditions?: string[]
	/**
	 * Skill-level expected effects (human-readable assertions about the
	 * outcome the runtime should produce). Defaults to `[]`.
	 */
	expects?: string[]
	/**
	 * Skill-level parameter declarations. Defaults to `{}`. The map key is the
	 * parameter name as it appears in the frontmatter.
	 */
	parameters?: Record<string, SkillParameter>
	/**
	 * Optional URL substring that further restricts the single auto-derived
	 * site rule. When provided, the rendered site rule becomes
	 * `{ host: manifest.site, urlContains: <this string> }` so the skill only
	 * matches when both predicates hold.
	 */
	sitesUrlContains?: string
}

export interface SkillExportResult {
	/** Skill name as written into frontmatter. */
	name: string
	/** Suggested filename for the ZIP (does not include path). */
	fileName: string
	/** ZIP contents — ready for `Blob` / `URL.createObjectURL`. */
	zip: Uint8Array
	/** SKILL.md text — handy for testing and previews. */
	skillMd: string
	/** atoms.json text — handy for testing and previews. */
	atomsJson: string
}

/**
 * Build a Phase 1 Skill bundle from a recorded ToolSetManifest.
 *
 * The manifest is the *source of truth* for atoms / macros / states; the
 * exporter only synthesises the SKILL.md wrapper around it. Everything else
 * (atom-name uniqueness, locator shape, macro references) is already enforced
 * by the manifest parser at recording time.
 */
export function exportManifestAsSkillZip(
	manifest: ToolSetManifest,
	options: SkillExportOptions = {}
): SkillExportResult {
	const recordedAt = options.recordedAt ?? new Date().toISOString()
	const version = normalizeVersion(options.version ?? manifest.version)

	const candidateName = options.name ?? slugifyForSkillName(manifest.site)
	const safeName = candidateName.length > 0 ? candidateName : 'recorded-skill'

	const description =
		options.description?.trim() ||
		manifest.description?.trim() ||
		`Recorded skill for ${manifest.site}.`

	const frontmatterValue: SkillFrontmatter = {
		name: safeName,
		description,
		version,
		sites: [
			{
				host: manifest.site,
				...(options.sitesUrlContains ? { urlContains: options.sitesUrlContains } : {}),
			},
		],
		businessDomain: options.businessDomain,
		preconditions: options.preconditions ?? [],
		expects: options.expects ?? [],
		parameters: options.parameters ?? {},
		provenance: {
			source: options.provenanceSource ?? 'agent-explored',
			recordedAt,
			selfVerified: options.selfVerified ?? false,
		},
	}

	// Validate up-front so a bad override (e.g. uppercase name) fails here
	// rather than at re-import time on the customer's machine.
	skillFrontmatterSchema.parse(frontmatterValue)

	const skillMd = renderSkillMd(frontmatterValue, options.body ?? renderDefaultBody(manifest))
	const atomsJson = JSON.stringify(
		{
			atoms: manifest.atoms,
			macros: manifest.macros,
			states: manifest.states,
		},
		null,
		2
	)

	const folder = safeName
	const zip = zipSync({
		[`${folder}/SKILL.md`]: strToU8(skillMd),
		[`${folder}/atoms.json`]: strToU8(atomsJson),
	})

	return {
		name: safeName,
		fileName: `${safeName}-v${version}.zip`,
		zip,
		skillMd,
		atomsJson,
	}
}

// ---- helpers ----

function renderSkillMd(frontmatter: SkillFrontmatter, body: string): string {
	const yaml = renderFrontmatterYaml(frontmatter)
	const trimmedBody = body.trim()
	return `---\n${yaml}---\n\n${trimmedBody}\n`
}

/**
 * Hand-rolled YAML renderer scoped to the SkillFrontmatter shape. Avoids
 * pulling `yaml`'s stringifier into the bundle just for one well-known schema,
 * and gives us full control over the field ordering and quoting style.
 */
function renderFrontmatterYaml(fm: SkillFrontmatter): string {
	const lines: string[] = []
	lines.push(`name: ${fm.name}`)
	lines.push(`description: ${quoteYamlScalar(fm.description)}`)
	lines.push(`version: ${fm.version}`)
	lines.push('sites:')
	for (const site of fm.sites) {
		const parts: string[] = []
		if (site.host) parts.push(`host: ${quoteYamlScalar(site.host)}`)
		if (site.hostPattern) parts.push(`hostPattern: ${quoteYamlScalar(site.hostPattern)}`)
		if (site.urlContains) parts.push(`urlContains: ${quoteYamlScalar(site.urlContains)}`)
		// Render each site as a single inline mapping for readability.
		lines.push(`  - { ${parts.join(', ')} }`)
	}
	if (fm.businessDomain) lines.push(`businessDomain: ${quoteYamlScalar(fm.businessDomain)}`)
	if (fm.preconditions.length > 0) {
		lines.push('preconditions:')
		for (const p of fm.preconditions) lines.push(`  - ${quoteYamlScalar(p)}`)
	}
	if (fm.expects.length > 0) {
		lines.push('expects:')
		for (const e of fm.expects) lines.push(`  - ${quoteYamlScalar(e)}`)
	}
	const paramEntries = Object.entries(fm.parameters)
	if (paramEntries.length > 0) {
		lines.push('parameters:')
		for (const [pname, p] of paramEntries) {
			lines.push(`  ${pname}:`)
			lines.push(`    type: ${p.type}`)
			lines.push(`    required: ${p.required}`)
			if (p.description) lines.push(`    description: ${quoteYamlScalar(p.description)}`)
		}
	}
	lines.push('provenance:')
	lines.push(`  source: ${fm.provenance.source}`)
	lines.push(`  recordedAt: ${quoteYamlScalar(fm.provenance.recordedAt)}`)
	lines.push(`  selfVerified: ${fm.provenance.selfVerified}`)
	return lines.join('\n') + '\n'
}

/**
 * Quote a YAML scalar conservatively. We always single-quote strings that
 * contain anything beyond plain word/punctuation characters so we don't have
 * to reason about YAML's many bareword pitfalls (`yes`, `no`, leading `-`,
 * embedded `:`, multilingual content, etc.).
 */
function quoteYamlScalar(input: string): string {
	if (/^[A-Za-z0-9_./@-]+$/.test(input) && !isYamlReservedWord(input)) {
		return input
	}
	// Single quotes only need to escape inner single quotes (by doubling).
	return `'${input.replace(/'/g, "''")}'`
}

function isYamlReservedWord(input: string): boolean {
	const lower = input.toLowerCase()
	return (
		lower === 'yes' ||
		lower === 'no' ||
		lower === 'true' ||
		lower === 'false' ||
		lower === 'null' ||
		lower === '~' ||
		lower === 'on' ||
		lower === 'off'
	)
}

function renderDefaultBody(manifest: ToolSetManifest): string {
	const lines: string[] = [`# ${manifest.site}`, '']
	if (manifest.description) {
		lines.push(manifest.description, '')
	}
	lines.push('## When to use', '')
	lines.push(
		`Use this skill when working on \`${manifest.site}\`. Replace this paragraph with the user-visible cue (button text, page title, or task wording) that should trigger the skill.`,
		''
	)

	if (manifest.macros.length > 0) {
		lines.push('## Macros', '')
		for (const macro of manifest.macros) {
			lines.push(`- **${macro.name}** — ${macro.description}`)
		}
		lines.push('')
	}

	if (manifest.states.length > 0) {
		lines.push('## States observed', '')
		for (const state of manifest.states) {
			lines.push(`- \`${state}\``)
		}
		lines.push('')
	}

	lines.push('## Notes', '')
	lines.push(
		'_Auto-generated body. Replace with the workflow narrative — when to invoke each macro, edge cases, what should NOT happen._'
	)
	return lines.join('\n')
}

function slugifyForSkillName(input: string): string {
	return input
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, '-')
		.replace(/^-+|-+$/g, '')
		.slice(0, 50)
}

function normalizeVersion(input: string | undefined): string {
	if (!input) return '0.1.0'
	if (/^\d+\.\d+\.\d+(?:[-+][\w.-]+)?$/.test(input)) return input
	const onlyDigits = /\d+(?:\.\d+){0,2}/.exec(input)?.[0]
	if (!onlyDigits) return '0.1.0'
	const parts = onlyDigits.split('.')
	while (parts.length < 3) parts.push('0')
	return parts.slice(0, 3).join('.')
}
