/**
 * parser — turns a ZIP blob into a `ParsedSkill`.
 *
 * Phase 1 ZIP layout (loose: optional top-level directory is tolerated):
 *
 *   skill.zip
 *   ├── SKILL.md          (or <prefix>/SKILL.md)
 *   └── atoms.json        (or <prefix>/atoms.json)
 *
 * Anything else inside the ZIP is ignored — we don't read code/, rules/,
 * examples/ etc. yet (those land in Phase 4 / 5).
 *
 * Errors throw `SkillParseError` with the field that failed so the UI can
 * point the user at the right file.
 */
import { unzipSync } from 'fflate'
import * as yaml from 'yaml'
import * as z from 'zod/v4'

import {
	type ParsedSkill,
	type SkillFrontmatter,
	SkillParseError,
	skillAtomsPayloadSchema,
	skillFrontmatterSchema,
	zodIssuesToSkillIssues,
} from './schema'

const SKILL_MD_BASENAME = 'SKILL.md'
const ATOMS_JSON_BASENAME = 'atoms.json'

const FRONTMATTER_REGEX = /^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/

interface ZipEntries {
	skillMdPath: string
	skillMdBytes: Uint8Array
	atomsJsonPath: string
	atomsJsonBytes: Uint8Array
}

/**
 * Decode a ZIP blob and locate the two files we care about. We require an
 * exact basename match; multiple SKILL.md inside one ZIP is ambiguous and
 * rejected upfront so a customer doesn't ship a confusing bundle.
 */
function findSkillEntries(zipBytes: Uint8Array): ZipEntries {
	let unzipped: Record<string, Uint8Array>
	try {
		unzipped = unzipSync(zipBytes)
	} catch (err) {
		const msg = err instanceof Error ? err.message : String(err)
		throw new SkillParseError('zip', `Failed to decompress ZIP: ${msg}`)
	}

	const skillCandidates: [string, Uint8Array][] = []
	const atomsCandidates: [string, Uint8Array][] = []

	for (const [path, bytes] of Object.entries(unzipped)) {
		// fflate emits directory entries with empty content and a trailing
		// slash — skip them.
		if (path.endsWith('/')) continue

		const basename = path.split('/').pop() ?? ''
		if (basename === SKILL_MD_BASENAME) {
			skillCandidates.push([path, bytes])
		} else if (basename === ATOMS_JSON_BASENAME) {
			atomsCandidates.push([path, bytes])
		}
	}

	if (skillCandidates.length === 0) {
		throw new SkillParseError(
			'zip',
			`ZIP is missing ${SKILL_MD_BASENAME}. Phase 1 skills require both ${SKILL_MD_BASENAME} and ${ATOMS_JSON_BASENAME} at the root or under a single top-level folder.`
		)
	}
	if (atomsCandidates.length === 0) {
		throw new SkillParseError(
			'zip',
			`ZIP is missing ${ATOMS_JSON_BASENAME}. Phase 1 skills require both ${SKILL_MD_BASENAME} and ${ATOMS_JSON_BASENAME}.`
		)
	}
	if (skillCandidates.length > 1 || atomsCandidates.length > 1) {
		throw new SkillParseError(
			'zip',
			`ZIP contains multiple ${SKILL_MD_BASENAME}/${ATOMS_JSON_BASENAME} entries. Phase 1 expects exactly one of each — package one skill per ZIP.`
		)
	}

	const [skillMdPath, skillMdBytes] = skillCandidates[0]
	const [atomsJsonPath, atomsJsonBytes] = atomsCandidates[0]

	return { skillMdPath, skillMdBytes, atomsJsonPath, atomsJsonBytes }
}

/**
 * Split SKILL.md into its YAML frontmatter and Markdown body. Frontmatter is
 * required — without it we have no `name`/`description`/`sites`, and the file
 * is not a valid skill. The body may be empty (we only warn-by-not-throwing).
 */
function splitFrontmatter(text: string): { frontmatterRaw: string; bodyMarkdown: string } {
	// Strip a UTF-8 BOM if present — saves one class of "looks fine but
	// doesn't parse" report from authors who edit on Windows.
	const stripped = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text

	const match = FRONTMATTER_REGEX.exec(stripped)
	if (!match) {
		throw new SkillParseError(
			'frontmatter',
			'SKILL.md is missing a YAML frontmatter block. Wrap the metadata between two `---` lines at the very top of the file.'
		)
	}

	return { frontmatterRaw: match[1], bodyMarkdown: match[2].trimStart() }
}

function parseFrontmatter(raw: string): SkillFrontmatter {
	let yamlValue: unknown
	try {
		yamlValue = yaml.parse(raw)
	} catch (err) {
		const msg = err instanceof Error ? err.message : String(err)
		throw new SkillParseError('frontmatter', `Frontmatter YAML is malformed: ${msg}`)
	}

	if (yamlValue == null || typeof yamlValue !== 'object') {
		throw new SkillParseError(
			'frontmatter',
			'Frontmatter must be a YAML mapping (key/value pairs).'
		)
	}

	const result = skillFrontmatterSchema.safeParse(yamlValue)
	if (!result.success) {
		throw new SkillParseError(
			'frontmatter',
			'Frontmatter does not satisfy the SKILL schema.',
			zodIssuesToSkillIssues(result.error)
		)
	}
	return result.data
}

function parseAtomsPayload(bytes: Uint8Array) {
	let json: unknown
	try {
		const text = new TextDecoder('utf-8').decode(bytes)
		json = JSON.parse(text)
	} catch (err) {
		const msg = err instanceof Error ? err.message : String(err)
		throw new SkillParseError('atoms', `atoms.json is not valid JSON: ${msg}`)
	}

	const result = skillAtomsPayloadSchema.safeParse(json)
	if (!result.success) {
		throw new SkillParseError(
			'atoms',
			'atoms.json does not satisfy the skill atoms schema.',
			zodIssuesToSkillIssues(result.error)
		)
	}
	return result.data
}

export interface ParseSkillZipOptions {
	/** Source filename, recorded into ParsedSkill.origin for the UI. */
	fileName?: string
	/** Override the loadedAt timestamp (mainly for deterministic tests). */
	loadedAt?: string
}

/**
 * Parse a ZIP `Blob` (or anything with `.arrayBuffer()`) into a ParsedSkill.
 * Throws `SkillParseError` on any structural / schema failure — callers should
 * surface `error.field` and `error.issues` to the user.
 */
export async function parseSkillZip(
	zip: Blob,
	options: ParseSkillZipOptions = {}
): Promise<ParsedSkill> {
	const buffer = await zip.arrayBuffer()
	const zipBytes = new Uint8Array(buffer)

	const entries = findSkillEntries(zipBytes)

	const skillMdText = new TextDecoder('utf-8').decode(entries.skillMdBytes)
	const { frontmatterRaw, bodyMarkdown } = splitFrontmatter(skillMdText)
	const frontmatter = parseFrontmatter(frontmatterRaw)
	const atomsPayload = parseAtomsPayload(entries.atomsJsonBytes)

	// Cross-reference check: macros may only refer to atoms / macros that
	// exist within the same skill. Re-using ToolSetManifest's validator keeps
	// the rules in one place.
	validateSkillReferences(frontmatter.name, atomsPayload.atoms, atomsPayload.macros)

	return {
		frontmatter,
		bodyMarkdown,
		atoms: atomsPayload.atoms,
		macros: atomsPayload.macros,
		states: atomsPayload.states,
		origin: {
			kind: 'zip',
			fileName: options.fileName ?? 'skill.zip',
			loadedAt: options.loadedAt ?? new Date().toISOString(),
		},
	}
}

/**
 * Mirror of toolset's manifest reference validation, scoped to a single
 * skill. Kept in this package so we don't widen toolset's public API just to
 * reuse a helper.
 */
function validateSkillReferences(
	skillName: string,
	atoms: ParsedSkill['atoms'],
	macros: ParsedSkill['macros']
): void {
	const atomNames = new Set(atoms.map((a) => a.name))
	const macroNames = new Set(macros.map((m) => m.name))

	const seen = new Set<string>()
	for (const n of [...atoms.map((a) => a.name), ...macros.map((m) => m.name)]) {
		if (seen.has(n)) {
			throw new SkillParseError(
				'atoms',
				`Skill "${skillName}" has duplicate tool name "${n}" (atom/macro names share a namespace).`
			)
		}
		seen.add(n)
	}

	for (const macro of macros) {
		for (const step of macro.steps) {
			if (step.kind === 'atom' && !atomNames.has(step.atom)) {
				throw new SkillParseError(
					'atoms',
					`Macro "${macro.name}" references unknown atom "${step.atom}".`
				)
			}
			if (step.kind === 'macro' && !macroNames.has(step.macro)) {
				throw new SkillParseError(
					'atoms',
					`Macro "${macro.name}" references unknown macro "${step.macro}".`
				)
			}
		}
	}
}

// Re-export Zod's error type-guard for callers that want a finer-grained
// error path than SkillParseError (e.g., field-level validation in a form).
export { z as zodForCallers }
