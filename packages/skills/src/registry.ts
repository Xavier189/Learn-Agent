/**
 * SkillRegistry — in-memory store of loaded skills.
 *
 * Phase 1 contract:
 *   - Pure in-memory. Persistence is the caller's job (the extension hook
 *     mirrors this state into chrome.storage.local). Keeping the registry
 *     storage-agnostic lets future hosts (Node, MCP) reuse it.
 *   - Deterministic ordering: insertion order is preserved when iterating, so
 *     two-skill compilations always produce the same merged tool surface.
 *   - Name uniqueness is enforced. A skill with a colliding name either
 *     overwrites (with `replace: true`) or throws — no silent drops.
 */
import { type ParsedSkill } from './schema'

export class SkillNameConflictError extends Error {
	readonly conflictingName: string

	constructor(name: string) {
		super(`A skill named "${name}" is already registered. Pass { replace: true } to overwrite.`)
		this.name = 'SkillNameConflictError'
		this.conflictingName = name
	}
}

export interface RegisterOptions {
	/** When true, overwrite any existing skill of the same name. */
	replace?: boolean
}

export class SkillRegistry {
	// Map preserves insertion order, which we lean on to keep compile output
	// deterministic across reloads of the same skill set.
	#skills = new Map<string, ParsedSkill>()

	/**
	 * Insert a parsed skill. Default behaviour throws on a name collision so
	 * a caller (e.g. the UI) can prompt the user before clobbering existing
	 * work. Use `replace: true` to confirm the overwrite.
	 */
	register(skill: ParsedSkill, options: RegisterOptions = {}): ParsedSkill {
		const name = skill.frontmatter.name
		if (this.#skills.has(name) && !options.replace) {
			throw new SkillNameConflictError(name)
		}
		this.#skills.set(name, skill)
		return skill
	}

	remove(name: string): boolean {
		return this.#skills.delete(name)
	}

	clear(): void {
		this.#skills.clear()
	}

	byName(name: string): ParsedSkill | null {
		return this.#skills.get(name) ?? null
	}

	list(): ParsedSkill[] {
		return [...this.#skills.values()]
	}

	get size(): number {
		return this.#skills.size
	}

	/**
	 * Return skills whose `sites` declarations match the given URL. Used by
	 * the UI to surface "this skill applies here" — Phase 1 still injects ALL
	 * loaded skills into the agent, so this is informational only.
	 *
	 * `urlInput` should be a full URL; we extract host for `host`/`hostPattern`
	 * checks and keep the original string for `urlContains`.
	 */
	resolve(urlInput: string): ParsedSkill[] {
		let host = ''
		try {
			host = new URL(urlInput).host
		} catch {
			// Not a parseable URL — only urlContains checks remain useful.
		}

		return this.list().filter((skill) =>
			skill.frontmatter.sites.some((site) => {
				if (site.host && host && site.host === host) return true
				if (site.hostPattern && host && hostMatchesPattern(host, site.hostPattern)) return true
				if (site.urlContains && urlInput.includes(site.urlContains)) return true
				return false
			})
		)
	}
}

/**
 * Minimal glob: supports a single leading `*.` wildcard ("*.example.com") and
 * a fully-qualified host ("example.com"). Anything more elaborate should
 * fall through to `urlContains` until we have a real router in Phase 2.
 */
function hostMatchesPattern(host: string, pattern: string): boolean {
	if (pattern === host) return true
	if (pattern.startsWith('*.')) {
		const tail = pattern.slice(2)
		return host === tail || host.endsWith(`.${tail}`)
	}
	return false
}
