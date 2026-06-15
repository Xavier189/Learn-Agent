/**
 * AskUserModal — renders a sidepanel modal when the agent calls `ask_user`.
 *
 * In learning mode the agent is encouraged to lean on the supervisor whenever
 * it's stuck, ambiguous, or about to do something risky. This modal is the
 * channel that surfaces those questions.
 *
 * The agent is suspended awaiting an answer; closing without answering is
 * intentionally not supported (would leave a dangling promise). Users can
 * always stop the agent from the main panel header to abort.
 */
import { HelpCircle, Send } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'

interface AskUserModalProps {
	question: string
	onAnswer: (answer: string) => void
}

export function AskUserModal({ question, onAnswer }: AskUserModalProps) {
	const [answer, setAnswer] = useState('')
	const ref = useRef<HTMLTextAreaElement>(null)

	useEffect(() => {
		ref.current?.focus()
	}, [])

	const submit = () => {
		const trimmed = answer.trim()
		if (!trimmed) return
		onAnswer(trimmed)
	}

	return (
		<div className="absolute inset-0 z-50 bg-background/95 backdrop-blur-sm flex items-end p-3 animate-in fade-in">
			<div className="w-full rounded-lg border bg-card shadow-lg p-4 space-y-3">
				<div className="flex items-start gap-2">
					<HelpCircle className="size-4 mt-0.5 text-primary shrink-0" />
					<div className="flex-1">
						<div className="text-[10px] uppercase tracking-wide text-muted-foreground mb-1">
							Agent 需要你的帮助
						</div>
						<p className="text-sm whitespace-pre-wrap">{question}</p>
					</div>
				</div>
				<Textarea
					ref={ref}
					value={answer}
					onChange={(e) => setAnswer(e.target.value)}
					onKeyDown={(e) => {
						if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
							e.preventDefault()
							submit()
						}
					}}
					placeholder="输入你的回答…(Enter 提交，Shift+Enter 换行)"
					rows={3}
					className="text-xs"
				/>
				<Button
					onClick={submit}
					disabled={!answer.trim()}
					className="w-full h-8 text-xs cursor-pointer"
				>
					<Send className="size-3" />
					回答 agent
				</Button>
			</div>
		</div>
	)
}
