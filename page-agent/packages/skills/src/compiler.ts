/**
 * compiler — turns a `ParsedSkill` into the `customTools` +
 * `systemInstructions` patch that PageAgentCore consumes.
 *
 * The whole point of Phase 1 is "no fork": we re-pack the skill into a
 * minimal `ToolSetManifest` shape and hand it to the existing `buildExecutor`
 * so the recorder, executor system prompt, atom-gating, and macro
 * compilation all stay exactly as they are.
 *
 * The only new thing the compiler does is prepend the SKILL.md body to the
 * system instructions so the LLM reads the human-written guidance before the
 * machine-generated executor preamble.
 */
import type { PageAgentTool } from '@page-agent/core'
import { type ToolSetManifest, buildExecutor } from '@page-agent/toolset'

import { type ParsedSkill, type SkillFrontmatter } from './schema'

export interface SkillCompileOptions {
	/**
	 * Forwarded to buildExecutor. Defaults to assist mode (raw DOM tools stay
	 * visible) so a skill behaves identically to a manifest of the same
	 * atoms.
	 */
	strict?: boolean
	/**
	 * Extra tools merged AFTER the skill's tools — the host (e.g. tabs) wins
	 * on name conflicts. Same semantics as buildExecutor's `extraTools`.
	 */
	extraTools?: Record<string, PageAgentTool | null>
	/**
	 * Extra system instructions appended to the end. Useful for stitching in
	 * a host-specific addendum (e.g. the extension's tab-management hint).
	 */
	extraSystemInstructions?: string
}

export interface SkillCompiled {
	customTools: Record<string, PageAgentTool | null>
	systemInstructions: string
}

/**
 * Compile a single skill. The returned shape is identical to what
 * `buildExecutor` returns for a manifest — by design, so MultiPageAgent can
 * spread the result without branching.
 */
export function skillToTools(skill: ParsedSkill, options: SkillCompileOptions = {}): SkillCompiled {
	const manifest = skillToManifest(skill)

	const built = buildExecutor(manifest, {
		extraTools: options.extraTools,
		// We compose our own preamble; let buildExecutor handle the executor
		// preamble + host extras as before.
		extraSystemInstructions: options.extraSystemInstructions,
		strict: options.strict ?? false,
	})

	const skillPreamble = renderSkillPreamble(skill.frontmatter, skill.bodyMarkdown)

	return {
		customTools: built.customTools,
		// Order: skill-author-written guidance first (highest signal for the
		// LLM), then the executor preamble + the host extras buildExecutor
		// already glued in. Joined with the same `---` separator buildExecutor
		// uses internally so the prompt reads as one document.
		systemInstructions: [skillPreamble, built.systemInstructions]
			.map((s) => s.trim())
			.filter(Boolean)
			.join('\n\n---\n\n'),
	}
}

/**
 * Compile multiple skills into a single tool surface. Atoms / macros across
 * skills share a global namespace (PageAgentCore can only register one tool
 * per name), so this enforces uniqueness up-front and produces an actionable
 * error pointing at the offender.
 */
export function skillsToTools(
	skills: ParsedSkill[],
	options: SkillCompileOptions = {}
): SkillCompiled {
	if (skills.length === 0) {
		return {
			customTools: options.extraTools ?? {},
			systemInstructions: options.extraSystemInstructions?.trim() ?? '',
		}
	}

	if (skills.length === 1) {
		return skillToTools(skills[0], options)
	}

	const merged: ToolSetManifest = {
		// `site` is required by the schema but only used by buildExecutor to
		// label the executor preamble. With multiple skills there's no single
		// site — pick a synthetic label so logs read sensibly.
		site: `multi-skill (${skills.map((s) => s.frontmatter.name).join(', ')})`,
		version: '0.0.0',
		description: skills.length === 1 ? skills[0].frontmatter.description : undefined,
		states: [],
		atoms: [],
		macros: [],
	}

	const stateSet = new Set<string>()
	const seenTool = new Map<string, string>() // toolName → owning skill name

	for (const skill of skills) {
		for (const s of skill.states) stateSet.add(s)

		for (const atom of skill.atoms) {
			const owner = seenTool.get(atom.name)
			if (owner && owner !== skill.frontmatter.name) {
				throw new Error(
					`Skill "${skill.frontmatter.name}" defines atom "${atom.name}" already owned by "${owner}". Phase 1 requires globally unique atom/macro names across loaded skills.`
				)
			}
			seenTool.set(atom.name, skill.frontmatter.name)
			merged.atoms.push(atom)
		}

		for (const macro of skill.macros) {
			const owner = seenTool.get(macro.name)
			if (owner && owner !== skill.frontmatter.name) {
				throw new Error(
					`Skill "${skill.frontmatter.name}" defines macro "${macro.name}" already owned by "${owner}". Phase 1 requires globally unique atom/macro names across loaded skills.`
				)
			}
			seenTool.set(macro.name, skill.frontmatter.name)
			merged.macros.push(macro)
		}
	}

	merged.states = [...stateSet]

	const built = buildExecutor(merged, {
		extraTools: options.extraTools,
		extraSystemInstructions: options.extraSystemInstructions,
		strict: options.strict ?? false,
	})

	const preambles = skills.map((s) => renderSkillPreamble(s.frontmatter, s.bodyMarkdown))
	const indexLine = `LOADED SKILLS (${skills.length}): ${skills
		.map((s) => `${s.frontmatter.name}@${s.frontmatter.version}`)
		.join(', ')}`

	return {
		customTools: built.customTools,
		systemInstructions: [indexLine, ...preambles, built.systemInstructions]
			.map((s) => s.trim())
			.filter(Boolean)
			.join('\n\n---\n\n'),
	}
}

/**
 * Repackage a parsed skill into a transient `ToolSetManifest`. We keep this
 * conversion local rather than baking it into ParsedSkill because Phase 2
 * (router) and Phase 3 (inducer) will both want to work with `ParsedSkill`
 * directly and only flatten when handing off to the executor.
 */
export function skillToManifest(skill: ParsedSkill): ToolSetManifest {
	const firstSite = skill.frontmatter.sites[0]
	const siteLabel =
		firstSite.host ??
		firstSite.hostPattern ??
		firstSite.urlContains ??
		// guaranteed by schema's refine, but keeps TS happy
		skill.frontmatter.name

	return {
		site: siteLabel,
		version: skill.frontmatter.version,
		description: skill.frontmatter.description,
		states: skill.states,
		atoms: skill.atoms,
		macros: skill.macros,
		// Phase 1: no createdAt round-trip — provenance.recordedAt holds the
		// authoritative timestamp now.
	}
}

// ---- helpers ----

function renderSkillPreamble(frontmatter: SkillFrontmatter, body: string): string {
	const header = [
		`# Loaded Skill: ${frontmatter.name}@${frontmatter.version}`,
		frontmatter.description.trim(),
	].join('\n\n')

	return body.trim().length > 0 ? `${header}\n\n${body.trim()}` : header
}
