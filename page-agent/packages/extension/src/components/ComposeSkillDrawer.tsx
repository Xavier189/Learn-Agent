/**
 * ComposeSkillDrawer — wraps the LLM-driven Skill synthesis flow in a
 * full-panel drawer that mirrors AskUserModal's visual language.
 *
 * State machine (kept in the parent so the user can reopen the drawer
 * without losing the draft):
 *
 *   idle       — drawer hidden
 *   composing  — Author LLM is running; only "Cancel" is interactive
 *   ready      — draft loaded; user edits SKILL.md / name and downloads
 *   failed     — error message + "Retry" / "Close"
 */
import { exportManifestAsSkillZip } from '@page-agent/skills'
import { Download, RefreshCw, Sparkles, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'

import type { ComposedSkill } from '@/agent/useAgent'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { Textarea } from '@/components/ui/textarea'
import { triggerBrowserDownload } from '@/lib/download'

export type ComposeState =
	| { phase: 'idle' }
	| { phase: 'composing'; modelHint?: string }
	| { phase: 'ready'; result: ComposedSkill }
	| { phase: 'failed'; error: string }

interface ComposeSkillDrawerProps {
	state: ComposeState
	onCancel: () => void
	onRetry: () => void
	onClose: () => void
}

export function ComposeSkillDrawer({ state, onCancel, onRetry, onClose }: ComposeSkillDrawerProps) {
	if (state.phase === 'idle') return null

	return (
		<div className="absolute inset-0 z-50 bg-background/95 backdrop-blur-sm flex flex-col animate-in fade-in">
			<div className="flex items-center justify-between p-3 border-b shrink-0">
				<div className="flex items-center gap-2">
					<Sparkles className="size-4 text-primary" />
					<span className="text-sm font-semibold">Compose Skill</span>
				</div>
				<Button
					variant="ghost"
					size="icon-sm"
					onClick={onClose}
					aria-label="Close"
					className="cursor-pointer"
				>
					<X className="size-3.5" />
				</Button>
			</div>

			<div className="flex-1 overflow-auto">
				{state.phase === 'composing' && (
					<ComposingView modelHint={state.modelHint} onCancel={onCancel} />
				)}
				{state.phase === 'failed' && (
					<FailedView error={state.error} onRetry={onRetry} onClose={onClose} />
				)}
				{state.phase === 'ready' && (
					<ReadyView result={state.result} onRetry={onRetry} onClose={onClose} />
				)}
			</div>
		</div>
	)
}

// ---- Composing -------------------------------------------------------------

function ComposingView({ modelHint, onCancel }: { modelHint?: string; onCancel: () => void }) {
	return (
		<div className="flex flex-col items-center justify-center gap-4 p-8 text-center min-h-full">
			<Spinner className="size-8 text-primary" />
			<div>
				<p className="text-sm font-medium">Composing skill from your recording…</p>
				{modelHint && (
					<p className="text-[11px] text-muted-foreground mt-1">
						via <span className="font-mono">{modelHint}</span>
					</p>
				)}
			</div>
			<Button variant="outline" size="sm" onClick={onCancel} className="cursor-pointer">
				Cancel
			</Button>
		</div>
	)
}

// ---- Failed ----------------------------------------------------------------

function FailedView({
	error,
	onRetry,
	onClose,
}: {
	error: string
	onRetry: () => void
	onClose: () => void
}) {
	return (
		<div className="flex flex-col gap-3 p-4">
			<div className="rounded-md border border-destructive/40 bg-destructive/5 p-3">
				<p className="text-xs font-semibold text-destructive mb-1">Compose failed</p>
				<p className="text-xs whitespace-pre-wrap break-words">{error}</p>
			</div>
			<div className="flex gap-2">
				<Button variant="outline" size="sm" onClick={onClose} className="flex-1 cursor-pointer">
					Close
				</Button>
				<Button size="sm" onClick={onRetry} className="flex-1 cursor-pointer">
					<RefreshCw className="size-3" />
					Retry
				</Button>
			</div>
		</div>
	)
}

// ---- Ready -----------------------------------------------------------------

function ReadyView({
	result,
	onRetry,
	onClose,
}: {
	result: ComposedSkill
	onRetry: () => void
	onClose: () => void
}) {
	// SKILL.md body is editable as a single textarea. Frontmatter is rendered
	// from the export options every time the user clicks Download — we only
	// expose the fields the user is likely to want to tweak (name + body).
	const [editedName, setEditedName] = useState(result.exportOptions.name ?? '')
	const [editedBody, setEditedBody] = useState(result.draft.body)
	const [showTrace, setShowTrace] = useState(false)

	// When the parent re-runs `composeSkill` and produces a fresh result, reset
	// the editable fields so they reflect the new draft.
	const lastResultRef = useRef(result)
	useEffect(() => {
		if (lastResultRef.current !== result) {
			lastResultRef.current = result
			setEditedName(result.exportOptions.name ?? '')
			setEditedBody(result.draft.body)
		}
	}, [result])

	const atomChanges = useMemo(() => {
		const list: { index: number; from: string; to: string; description?: string }[] = []
		const before = result.trace.manifest.atoms
		const after = result.patchedManifest.atoms
		// `patchedManifest.atoms` may be reordered by reconcileAtomNames, but
		// the canonical mapping is "draft.atomOverrides[i].index → final
		// name". Show entries that the LLM actually edited.
		for (const ov of result.draft.atomOverrides) {
			const original = before[ov.index]
			if (!original) continue
			// Find the post-reconcile name by looking up the override target's
			// new name in the patched manifest. We iterate on display only —
			// minor mismatch is fine here.
			const final = after.find((a) => a.name === ov.name)?.name ?? ov.name ?? original.name
			list.push({
				index: ov.index,
				from: original.name,
				to: final,
				description: ov.description,
			})
		}
		return list
	}, [result])

	const handleDownload = () => {
		const trimmedName = editedName.trim() || 'recorded-skill'
		const exportResult = exportManifestAsSkillZip(result.patchedManifest, {
			...result.exportOptions,
			name: trimmedName,
			body: editedBody,
		})
		triggerBrowserDownload(exportResult.zip, exportResult.fileName)
		onClose()
	}

	return (
		<div className="flex flex-col gap-3 p-3">
			<div className="flex flex-col gap-1.5">
				<label htmlFor="skill-name" className="text-xs text-muted-foreground">
					Skill name
				</label>
				<Input
					id="skill-name"
					value={editedName}
					onChange={(e) => setEditedName(e.target.value)}
					className="text-xs h-8 font-mono"
				/>
				<p className="text-[10px] text-muted-foreground">
					Lowercase, kebab-case. Drives the ZIP filename.
				</p>
			</div>

			<div className="flex flex-col gap-1.5">
				<label htmlFor="skill-body" className="text-xs text-muted-foreground">
					SKILL.md body (Markdown)
				</label>
				<Textarea
					id="skill-body"
					value={editedBody}
					onChange={(e) => setEditedBody(e.target.value)}
					rows={14}
					className="text-xs font-mono leading-relaxed"
				/>
				<p className="text-[10px] text-muted-foreground">
					Frontmatter (sites, parameters, provenance) is generated from the draft on download.
				</p>
			</div>

			{atomChanges.length > 0 && (
				<details className="rounded-md border bg-muted/30 p-2.5">
					<summary className="text-xs font-medium cursor-pointer">
						Atom renames ({atomChanges.length})
					</summary>
					<ul className="mt-2 space-y-1 text-[11px]">
						{atomChanges.map((c) => (
							<li key={c.index} className="flex flex-col gap-0.5">
								<span className="font-mono">
									<span className="text-muted-foreground">{c.from}</span>
									<span className="mx-1">→</span>
									<span className="text-foreground">{c.to}</span>
								</span>
								{c.description && (
									<span className="text-muted-foreground leading-snug">{c.description}</span>
								)}
							</li>
						))}
					</ul>
				</details>
			)}

			<details
				className="rounded-md border bg-muted/30 p-2.5"
				open={showTrace}
				onToggle={(e) => setShowTrace((e.target as HTMLDetailsElement).open)}
			>
				<summary className="text-xs font-medium cursor-pointer">Trace fed to the model</summary>
				<pre className="mt-2 text-[10px] font-mono whitespace-pre-wrap break-words max-h-64 overflow-auto">
					{JSON.stringify(
						{
							site: result.trace.site,
							atoms: result.trace.rawAtoms,
							steps: result.trace.steps.length,
							modelName: result.modelName,
						},
						null,
						2
					)}
				</pre>
			</details>

			<div className="flex gap-2 pt-1">
				<Button variant="outline" size="sm" onClick={onClose} className="cursor-pointer">
					Cancel
				</Button>
				<Button variant="outline" size="sm" onClick={onRetry} className="cursor-pointer">
					<RefreshCw className="size-3" />
					Recompose
				</Button>
				<Button size="sm" onClick={handleDownload} className="flex-1 cursor-pointer">
					<Download className="size-3" />
					Download ZIP
				</Button>
			</div>
		</div>
	)
}
