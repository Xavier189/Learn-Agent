/**
 * MacroCrystal — knowledge-deposit animation that fires once per learned macro.
 *
 * When the explorer ends a macro, a card flies in from the bottom of the
 * sidepanel, hovers briefly so the user can read what was learned, then
 * shrinks toward the header's manifest button (top-right corner) to suggest
 * the new tool was filed away into the manifest. A `<Sparkles />` glyph
 * carries the celebratory tone without us needing a full particle system.
 *
 * Multiple crystals may be in flight at once — the parent maintains a queue
 * keyed by id, and `onComplete` removes each item once its keyframes settle.
 *
 * The visual is intentionally lightweight: no shared confetti / no portal /
 * no global state. Each crystal renders inside the sidepanel's relative
 * container and respects its bounds.
 */
import { Sparkles } from 'lucide-react'
import { motion } from 'motion/react'

interface MacroCrystalProps {
	id: string
	name: string
	stepCount: number
	onComplete: (id: string) => void
}

export function MacroCrystal({ id, name, stepCount, onComplete }: MacroCrystalProps) {
	return (
		<motion.div
			// Pointer-events: none — the crystal is decoration, not interaction.
			// Position absolute inside the sidepanel root so it can drift toward
			// the header (top: 0) without escaping the viewport.
			className="pointer-events-none absolute z-40"
			initial={{
				bottom: 96,
				right: 16,
				opacity: 0,
				scale: 0.6,
				rotate: -8,
			}}
			animate={{
				// Four-stage path with a generous read window:
				// 0%   — invisible at bottom-right (initial)
				// 12%  — fully visible, settled
				// 80%  — still settled (long read window — most of the duration)
				// 100% — flown upward toward the header, faded out
				bottom: [96, 96, 96, '100%'],
				right: [16, 16, 16, 12],
				opacity: [0, 1, 1, 0],
				scale: [0.6, 1, 1, 0.2],
				rotate: [-8, 0, 0, 6],
			}}
			transition={{
				// 6s total: ~0.7s fade-in, ~4s steady, ~1.3s fly-out.
				// The previous 3.2s with 60% steady window only gave ~1.9s of
				// readable hold — too brief to actually parse the macro name.
				duration: 6,
				times: [0, 0.12, 0.8, 1],
				ease: 'easeInOut',
			}}
			onAnimationComplete={() => onComplete(id)}
			style={{ pointerEvents: 'none' }}
		>
			<div
				className="rounded-lg border shadow-lg px-3 py-2 backdrop-blur-sm flex items-center gap-2"
				style={{
					background: 'color-mix(in oklch, var(--brand-accent) 16%, var(--card))',
					borderColor: 'var(--brand-accent)',
					boxShadow: '0 6px 24px var(--brand-accent-glow, rgba(0,0,0,0.15))',
				}}
			>
				<Sparkles className="size-4 shrink-0" style={{ color: 'var(--brand-accent)' }} />
				<div className="min-w-0">
					<div
						className="text-[10px] uppercase tracking-wide"
						style={{ color: 'var(--brand-accent)' }}
					>
						学到一个工具
					</div>
					<div className="text-xs font-medium truncate" title={name}>
						{name}
					</div>
					<div className="text-[10px] text-muted-foreground">{stepCount} 步</div>
				</div>
			</div>
		</motion.div>
	)
}
