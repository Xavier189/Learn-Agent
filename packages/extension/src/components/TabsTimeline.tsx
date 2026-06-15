/**
 * TabsTimeline — bird's-eye chip strip showing every tab the agent is
 * driving, with the current tab highlighted by `--brand-accent`. Single-tab
 * sessions intentionally render nothing (the parent gates on `tabs.length > 1`)
 * because a one-chip strip is just noise.
 *
 * Each chip carries a small step badge derived from history (steps that
 * happened on that tab id). For now we approximate "steps per tab" by
 * counting historical events that mention the tab — HistoricalEvent does not
 * carry a tabId today, so we fall back to "the current tab accumulates new
 * steps" and don't try to back-fill earlier tabs. Good enough for a demo
 * signal; the roadmap entry "PR-style replay" would replace this with a real
 * per-step tabId.
 */
import { motion } from 'motion/react'

import type { TabMeta } from '@/agent/TabsController'

interface TabsTimelineProps {
	tabs: TabMeta[]
	currentTabId: number | null
	stepsByTab?: Record<number, number>
}

export function TabsTimeline({ tabs, currentTabId, stepsByTab }: TabsTimelineProps) {
	if (tabs.length < 2) return null

	return (
		<div
			className="border-b px-2 py-1.5 flex items-center gap-1 overflow-x-auto"
			style={{ background: 'color-mix(in oklch, var(--brand-accent) 4%, var(--background))' }}
		>
			{tabs.map((tab, i) => {
				const isCurrent = tab.id === currentTabId
				const steps = stepsByTab?.[tab.id] ?? 0
				const label = formatTabLabel(tab)
				return (
					<div key={tab.id} className="flex items-center gap-1 shrink-0">
						{i > 0 && (
							<svg
								className="shrink-0"
								width="14"
								height="10"
								viewBox="0 0 14 10"
								aria-hidden="true"
							>
								<motion.path
									d="M1 5 H 13"
									stroke="var(--brand-accent)"
									strokeWidth="1.5"
									strokeLinecap="round"
									strokeDasharray="3 3"
									initial={{ pathLength: 0, opacity: 0.3 }}
									animate={{ pathLength: 1, opacity: 0.8 }}
									transition={{ duration: 0.4, ease: 'easeOut' }}
								/>
							</svg>
						)}
						<motion.div
							layout
							initial={{ scale: 0.85, opacity: 0 }}
							animate={{ scale: 1, opacity: 1 }}
							transition={{ duration: 0.25 }}
							className={[
								'relative px-2 h-6 rounded-md flex items-center gap-1 text-[10px] cursor-default border',
								isCurrent ? 'font-medium' : 'text-muted-foreground border-transparent bg-muted/40',
							].join(' ')}
							style={
								isCurrent
									? {
											borderColor: 'var(--brand-accent)',
											background: 'color-mix(in oklch, var(--brand-accent) 18%, var(--card))',
											boxShadow: '0 0 0 1px var(--brand-accent-glow)',
										}
									: undefined
							}
							title={tab.url || tab.title || `Tab ${tab.id}`}
						>
							<span
								className="size-1.5 rounded-full"
								style={{
									background: isCurrent ? 'var(--brand-accent)' : 'currentColor',
									opacity: isCurrent ? 1 : 0.5,
								}}
							/>
							<span className="max-w-[7rem] truncate">{label}</span>
							{steps > 0 && (
								<span
									className="ml-0.5 px-1 rounded text-[9px] tabular-nums"
									style={{
										background: isCurrent
											? 'var(--brand-accent)'
											: 'color-mix(in oklch, var(--muted-foreground) 35%, transparent)',
										color: isCurrent ? 'var(--primary-foreground)' : 'inherit',
									}}
								>
									{steps}
								</span>
							)}
						</motion.div>
					</div>
				)
			})}
		</div>
	)
}

function formatTabLabel(tab: TabMeta): string {
	if (tab.title && tab.title.trim()) return tab.title
	if (tab.url) {
		try {
			const u = new URL(tab.url)
			return u.hostname || u.pathname
		} catch {
			// fall through
		}
	}
	return `Tab ${tab.id}`
}
