/**
 * Prompts and trace renderers for the Skill Author flow.
 *
 * The author LLM receives a single user message containing every relevant
 * piece of evidence from a learning session: the user's brief, the recorded
 * atoms / macros / states, and the agent's step-by-step reasoning trail. It
 * must respond by calling the `submit_skill` tool exactly once with the full
 * `SkillDraft` payload.
 *
 * Locators are intentionally NOT included in the trace — the author must not
 * see, reason about, or rewrite locators. They live solely in the manifest
 * the caller already has on hand.
 */
import type { SynthesisTrace } from './author.types'

export const SKILL_AUTHOR_SYSTEM_PROMPT = `You are a senior Skill author for the Page Agent runtime. Your job is to take an exploratory recording — the agent's recorded atoms, macros, page states, and step-by-step reasoning — and turn it into a clean, reusable Skill specification.

You will produce a single structured response by calling the \`submit_skill\` tool exactly once. Do not narrate; do not call any other tool.

## What to produce

1. **name** — a lowercase kebab-case identifier for this skill (e.g. \`clourge-outbound-call\`, \`crm-lead-sync\`). Format: \`{domain-keyword}-{function-keyword}\`. The domain keyword should be derived from the site URL (e.g. "clourge" from "clourge.jd.com"). The function keyword should describe the main business action (e.g. "outbound-call", "login-nav", "customer-detail"). Must be 1-64 chars, matching \`^[a-z][a-z0-9-]{0,63}$\`.
2. **description** — one sentence that tells a future agent *when* to invoke this skill. Surface the user-visible cue (button text, page title, task wording). Avoid generic phrases like "automate this site".
3. **body** — Markdown body of \`SKILL.md\` (no frontmatter, no triple-dashes). Recommended structure:
   - \`# <Skill title>\` (Title Case, human-readable; not the slug)
   - \`## When to use\` — concrete triggers
   - \`## Steps\` — narrate the workflow as the agent should execute it, referencing macros/atoms by their **final** names
   - \`## Inputs\` (optional) — what parameters the caller must provide and where they go
   - \`## Caveats\` (optional) — failure modes you observed in the trace
4. **atomOverrides** — for each recorded atom, when the current name is auto-generated (\`click_xxx_3\`, \`input_4\`, etc.) or unclear, give it a semantic name. Always rewrite the description into a human-readable one-liner. Fill \`preconditions\` / \`expectedEffect\` only when the trace makes them obvious.
5. **macroOverrides** — same treatment for macros. You may rename to a clearer business term, but do not invent steps that were not recorded.
6. **businessDomain / preconditions / expects / parameters / sitesUrlContains** — fill when you can derive them from the brief or the trace. Otherwise omit.

## Hard rules

- The skill \`name\` field must match \`^[a-z][a-z0-9-]{0,63}$\` (kebab-case, ≤64 chars). Derive the domain part from the site URL hostname; derive the function part from the primary business action.
- Atom and macro \`name\` fields must match \`^[a-z][a-z0-9_]*$\` (snake_case). They must be unique across the whole skill — no atom name can collide with another atom or any macro name.
- Reference atoms by **\`index\`** from the input (the integer in \`Atoms[i].index\`). That is the only stable handle.
- Reference macros by their **\`currentName\`**. Macro counts are small and names are usually authored by the human.
- Do NOT mention, infer, or rewrite locators. They are deliberately omitted from the trace.
- Do NOT invent steps the agent did not actually take. If the trace shows a dead end or backtrack, mention it under \`## Caveats\` rather than weaving it into \`## Steps\`.
- Match the language of the user's task brief: if they wrote it in Chinese, write \`description\` and \`body\` in Chinese; if in English, in English.

## Quality bar

A reader who has never seen the recording should be able to read \`SKILL.md\` and immediately know when to invoke the skill, what it expects, and what to verify after it runs.`

/**
 * Render the trace as a single user message. The structure is plain Markdown
 * because the author LLM is a chat model and JSON-only payloads tend to lose
 * the narrative thread of a multi-step agent run.
 */
export function renderTraceAsUserMessage(trace: SynthesisTrace): string {
	const out: string[] = []

	out.push('# Recording context')
	out.push('')
	out.push(`- **Site**: \`${trace.site}\``)
	if (trace.manifest.description) {
		out.push(`- **Manifest description**: ${trace.manifest.description}`)
	}
	out.push('')

	out.push('## Task brief (verbatim from the user)')
	out.push('')
	out.push(trace.taskBrief.trim() || '_(no brief provided)_')
	out.push('')

	out.push('## States observed')
	out.push('')
	if (trace.manifest.states.length === 0) {
		out.push('_(none recorded)_')
	} else {
		for (const s of trace.manifest.states) out.push(`- \`${s}\``)
	}
	out.push('')

	out.push('## Atoms (one row per recorded interaction)')
	out.push('')
	out.push(
		'> Reference an atom by its `index` when emitting `atomOverrides`. The current name may be auto-generated; replace it with something semantic when needed.'
	)
	out.push('')
	if (trace.rawAtoms.length === 0) {
		out.push('_(no atoms recorded)_')
	} else {
		for (const a of trace.rawAtoms) {
			const macroBadge = a.macroName ? `  · macro=\`${a.macroName}\`` : ''
			const text = a.elementText ? `  · text=${JSON.stringify(a.elementText)}` : ''
			const params = a.paramSample ? `  · sampleParams=${JSON.stringify(a.paramSample)}` : ''
			out.push(
				`- \`[${a.index}]\` action=\`${a.action}\`${text}${params}${macroBadge}  · currentName=\`${a.currentName}\``
			)
		}
	}
	out.push('')

	out.push('## Macros (recorded business flows)')
	out.push('')
	if (trace.manifest.macros.length === 0) {
		out.push('_(none recorded)_')
	} else {
		for (const m of trace.manifest.macros) {
			out.push(`### \`${m.name}\``)
			out.push(`- description: ${m.description}`)
			if (m.preconditions?.length) {
				out.push(`- preconditions: ${m.preconditions.join('; ')}`)
			}
			if (m.expectedEffect) {
				out.push(`- expectedEffect: ${m.expectedEffect}`)
			}
			out.push(`- steps:`)
			for (const step of m.steps) {
				if (step.kind === 'atom') {
					out.push(`  - atom \`${step.atom}\``)
				} else {
					out.push(`  - macro \`${step.macro}\``)
				}
			}
			out.push('')
		}
	}

	out.push("## Step trace (the agent's reasoning, in order)")
	out.push('')
	if (trace.steps.length === 0) {
		out.push('_(no steps recorded)_')
	} else {
		for (const step of trace.steps) {
			out.push(`### Step ${step.index} — tool: \`${step.tool}\``)
			if (step.evaluation) out.push(`- evaluation_previous_goal: ${step.evaluation}`)
			if (step.memory) out.push(`- memory: ${step.memory}`)
			if (step.nextGoal) out.push(`- next_goal: ${step.nextGoal}`)
			out.push(`- input: \`${jsonOneLine(step.toolInput)}\``)
			out.push(`- output (truncated): ${step.toolOutputSnippet}`)
			out.push('')
		}
	}

	return out.join('\n')
}

function jsonOneLine(value: unknown): string {
	try {
		const s = JSON.stringify(value)
		if (s === undefined) return String(value)
		return s.length > 280 ? `${s.slice(0, 280)}…` : s
	} catch {
		return String(value)
	}
}
