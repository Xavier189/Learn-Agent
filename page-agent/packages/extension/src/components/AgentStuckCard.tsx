/**
 * AgentStuckCard — overlay shown after consecutive failures, asking the
 * supervisor for a nudge in friendlier language than the raw error.
 *
 * Positioned identically to AskUserModal so the chat surface always falls
 * into the same "agent paused, awaiting human" UX. Three branches:
 *   - 我来帮忙 — supervisor types a hint. The hint is fed back into the
 *     normal pendingQuestion.resolve channel, surfacing as if the agent had
 *     called ask_user. This means we don't need a second cross-world
 *     plumbing pathway for "supervisor unblocks me" — we reuse the
 *     channel that already exists.
 *   - 再试一次 — closes the card without doing anything else. The agent
 *     is already retrying (errors trigger the autoretry path inside the
 *     core loop), so this is mostly a "stop bothering me" button.
 *   - 跳过 — same: closes the card. The agent will continue from its
 *     normal control flow on the next tick. We deliberately don't try to
 *     inject a "skip" instruction because that would require a separate
 *     channel and could surprise the agent mid-thought.
 */
import { HelpCircle, RotateCw, Send, SkipForward } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import type { PersonaOutput } from '@/lib/persona'

interface AgentStuckCardProps {
	persona: PersonaOutput
	/** Called when the supervisor types a hint. Receives the trimmed text. */
	onHelp: (hint: string) => void
	/** Called when the supervisor dismisses the card without typing. */
	onDismiss: (reason: 'retry' | 'skip') => void
}

export function AgentStuckCard({ persona, onHelp, onDismiss }: AgentStuckCardProps) {
	const [showInput, setShowInput] = useState(false)
	const [text, setText] = useState('')
	const ref = useRef<HTMLTextAreaElement>(null)

	useEffect(() => {
		if (showInput) ref.current?.focus()
	}, [showInput])

	const submit = () => {
		const trimmed = text.trim()
		if (!trimmed) return
		onHelp(trimmed)
	}

	return (
		<div className="absolute inset-0 z-50 bg-background/95 backdrop-blur-sm flex items-end p-3 animate-in fade-in">
			<div
				className="w-full rounded-lg border bg-card shadow-lg p-4 space-y-3"
				style={{ borderColor: 'var(--brand-accent)' }}
			>
				<div className="flex items-start gap-2">
					<HelpCircle className="size-4 mt-0.5 shrink-0" style={{ color: 'var(--brand-accent)' }} />
					<div className="flex-1">
						<div className="text-[10px] uppercase tracking-wide text-muted-foreground mb-1">
							Agent 卡住了
						</div>
						<p className="text-sm whitespace-pre-wrap">{persona.headline}</p>
						{persona.hint && <p className="text-xs text-muted-foreground mt-1.5">{persona.hint}</p>}
					</div>
				</div>

				{showInput ? (
					<div className="space-y-2">
						<Textarea
							ref={ref}
							value={text}
							onChange={(e) => setText(e.target.value)}
							onKeyDown={(e) => {
								if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
									e.preventDefault()
									submit()
								}
							}}
							placeholder="告诉 agent 该怎么做…(Enter 提交)"
							rows={3}
							className="text-xs"
						/>
						<div className="flex gap-2">
							<Button
								onClick={() => setShowInput(false)}
								variant="ghost"
								size="sm"
								className="h-8 text-xs cursor-pointer"
							>
								取消
							</Button>
							<Button
								onClick={submit}
								disabled={!text.trim()}
								className="flex-1 h-8 text-xs cursor-pointer"
							>
								<Send className="size-3" />
								发送给 agent
							</Button>
						</div>
					</div>
				) : (
					<div className="grid grid-cols-3 gap-2">
						<Button onClick={() => setShowInput(true)} className="h-8 text-xs cursor-pointer">
							<Send className="size-3" />
							我来帮忙
						</Button>
						<Button
							onClick={() => onDismiss('retry')}
							variant="outline"
							className="h-8 text-xs cursor-pointer"
						>
							<RotateCw className="size-3" />
							再试一次
						</Button>
						<Button
							onClick={() => onDismiss('skip')}
							variant="ghost"
							className="h-8 text-xs cursor-pointer"
						>
							<SkipForward className="size-3" />
							跳过
						</Button>
					</div>
				)}
			</div>
		</div>
	)
}
