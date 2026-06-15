/**
 * persona.ts — turns raw agent failures into friendly, in-character lines for
 * the supervisor.
 *
 * The agent's underlying errors are precise but unfriendly ("element index 17
 * not found", "TimeoutError: Navigation exceeded 30000 ms"). Surfacing that
 * raw text in a stuck-card makes the agent feel mechanical and the user feel
 * like a debugger. This module rewrites a small, well-known set of recurring
 * errors into first-person Chinese sentences and pairs each with a hint about
 * what kind of help would unblock the agent.
 *
 * Falls back to a generic "我不太确定怎么处理" line for anything we don't
 * recognise — surfacing the original message as supplementary detail so we
 * never *hide* the failure, only soften the frame.
 */

export interface PersonaOutput {
	/** First-person friendly line shown as the headline. */
	headline: string
	/** Optional shorter follow-up that explains what kind of help would help. */
	hint?: string
	/** The original raw error, kept around so power users can still see it. */
	rawMessage: string
}

interface PersonaContext {
	/** Last tool the agent attempted, e.g. "click_element_by_index". */
	tool?: string
	/** Last tool input as JSON-serialisable structure, used only for the hint. */
	input?: unknown
}

interface PersonaRule {
	/** Pattern matched against the raw error (case-insensitive). */
	pattern: RegExp
	headline: string
	hint?: string
}

// Order matters — first match wins. Keep the more specific rules at the top.
const RULES: PersonaRule[] = [
	{
		pattern: /element.*not.*found|getelementbyindex|index .* not in selector map/i,
		headline: '我刚才看到的那个元素，现在找不到了。',
		hint: '页面可能已经变了。能告诉我现在该点哪个吗？',
	},
	{
		pattern: /timeout|timed out|exceeded \d+ ms/i,
		headline: '页面加载有点慢，我等了很久也没有响应。',
		hint: '要不要等等再试，或者直接跳过这一步？',
	},
	{
		pattern: /navigation|net::|err_/i,
		headline: '我打不开这个页面，网络好像出了点问题。',
		hint: '检查一下网络或者目标地址是不是正确的？',
	},
	{
		pattern: /no element matched any locator/i,
		headline: '我之前学到的那个按钮，在当前页面找不到了。',
		hint: '页面布局可能变了。能帮我重新指一下吗？',
	},
	{
		pattern: /not a <select>|not a select element/i,
		headline: '这个元素不是下拉框，我不知道怎么选项。',
		hint: '要不要换一种交互方式？',
	},
	{
		pattern: /permission|denied|forbidden|403/i,
		headline: '这个操作我没有权限。',
		hint: '是不是需要先登录，或者切到有权限的账号？',
	},
	{
		pattern: /captcha|verification/i,
		headline: '这里出现了验证码，我没法自己过去。',
		hint: '能帮我手动验证一下吗？',
	},
	{
		pattern: /rate limit|429/i,
		headline: '系统说我点得太快了，先暂停一下。',
		hint: '过几秒再试一次会不会好点？',
	},
]

export function personalizeError(rawMessage: string, ctx: PersonaContext = {}): PersonaOutput {
	const trimmed = rawMessage.trim()
	for (const rule of RULES) {
		if (rule.pattern.test(trimmed)) {
			return {
				headline: rule.headline,
				hint: enrichHint(rule.hint, ctx),
				rawMessage: trimmed,
			}
		}
	}
	return {
		headline: '我遇到了一个不太确定的问题。',
		hint: trimmed
			? `底层错误：${trimmed.slice(0, 200)}${trimmed.length > 200 ? '…' : ''}`
			: '能告诉我接下来该怎么做吗？',
		rawMessage: trimmed,
	}
}

function enrichHint(hint: string | undefined, ctx: PersonaContext): string | undefined {
	if (!hint) return undefined
	if (!ctx.tool) return hint
	// Prepend the tool the agent was using so the supervisor has context
	// without us also leaking the entire input payload — that's available
	// via the raw message line in the card if they want it.
	return `（刚才在用 \`${ctx.tool}\`）${hint}`
}
