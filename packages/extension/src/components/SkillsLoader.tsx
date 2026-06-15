/**
 * SkillsLoader — sidepanel UI for managing Phase 1 Skill ZIP uploads.
 *
 * Drag-drop file area + summary list + enable/disable toggle.
 *
 * Two axes per skill set:
 *   - Loaded   : the ParsedSkill is in chrome.storage.local. Survives reloads.
 *   - Enabled  : a single master switch (skillsEnabled) controls whether ALL
 *                loaded skills are folded into the agent. Per-skill enable
 *                lands later — Phase 1 keeps the surface narrow.
 */
import { type ParsedSkill, SkillNameConflictError, SkillParseError } from '@page-agent/skills'
import { CornerUpLeft, FileJson, Library, RefreshCw, Trash2, Upload } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'

interface SkillsLoaderProps {
	skills: ParsedSkill[]
	enabled: boolean
	onLoad: (file: File, options?: { replace?: boolean }) => Promise<ParsedSkill>
	onUnload: (name: string) => void
	onClearAll: () => void
	onEnabledChange: (enabled: boolean) => void
	onCancel?: () => void
	headerExtras?: React.ReactNode
}

interface PendingReplace {
	file: File
	skillName: string
}

export function SkillsLoader({
	skills,
	enabled,
	onLoad,
	onUnload,
	onClearAll,
	onEnabledChange,
	onCancel,
	headerExtras,
}: SkillsLoaderProps) {
	const [error, setError] = useState<SkillError | null>(null)
	const [dragOver, setDragOver] = useState(false)
	const [pendingReplace, setPendingReplace] = useState<PendingReplace | null>(null)
	const [busy, setBusy] = useState(false)

	const handleFile = async (file: File, replace = false) => {
		setError(null)
		setBusy(true)
		try {
			await onLoad(file, { replace })
			setPendingReplace(null)
		} catch (err) {
			if (err instanceof SkillNameConflictError) {
				// Surface the conflict as a confirm prompt instead of a hard
				// failure — the user almost always means "replace" but should
				// see it before clobbering existing work.
				setPendingReplace({ file, skillName: err.conflictingName })
			} else {
				setError(toSkillError(err))
			}
		} finally {
			setBusy(false)
		}
	}

	const handleDrop = (e: React.DragEvent) => {
		e.preventDefault()
		setDragOver(false)
		const file = e.dataTransfer.files[0]
		if (file) handleFile(file)
	}

	const handlePickFile = () => {
		const input = document.createElement('input')
		input.type = 'file'
		input.accept = '.zip,application/zip'
		input.onchange = () => {
			const file = input.files?.[0]
			if (file) handleFile(file)
		}
		input.click()
	}

	const handleConfirmReplace = () => {
		if (pendingReplace) {
			void handleFile(pendingReplace.file, true)
		}
	}

	const handleCancelReplace = () => {
		setPendingReplace(null)
	}

	return (
		<div className="flex flex-col h-screen bg-background">
			<header className="flex items-center justify-between border-b px-3 py-2">
				<div className="flex items-center gap-2">
					<Library className="size-4 text-muted-foreground" />
					<span className="text-sm font-medium">Skills</span>
					{skills.length > 0 && (
						<span className="text-[10px] font-mono text-muted-foreground">× {skills.length}</span>
					)}
				</div>
				<div className="flex items-center gap-1">
					{headerExtras}
					{onCancel && (
						<Button
							variant="ghost"
							size="icon-sm"
							onClick={onCancel}
							aria-label="Back"
							className="cursor-pointer"
							title="返回"
						>
							<CornerUpLeft className="size-3.5" />
						</Button>
					)}
				</div>
			</header>

			<div className="flex-1 overflow-y-auto p-4 space-y-4">
				{skills.length > 0 && (
					<>
						<EnabledToggle enabled={enabled} onEnabledChange={onEnabledChange} />
						<SkillList skills={skills} onUnload={onUnload} onClearAll={onClearAll} />
					</>
				)}

				<div
					onDragOver={(e) => {
						e.preventDefault()
						setDragOver(true)
					}}
					onDragLeave={() => setDragOver(false)}
					onDrop={handleDrop}
					onClick={handlePickFile}
					className={[
						'rounded-lg border-2 border-dashed p-8 text-center cursor-pointer transition-colors',
						busy ? 'opacity-60 pointer-events-none' : '',
						dragOver
							? 'border-primary bg-primary/5'
							: 'border-input hover:border-foreground/40 hover:bg-muted/30',
					].join(' ')}
				>
					<Upload className="size-8 mx-auto mb-3 text-muted-foreground" />
					<p className="text-sm font-medium mb-1">
						{skills.length === 0 ? '加载第一个 Skill' : '上传新的 Skill'}
					</p>
					<p className="text-xs text-muted-foreground">拖拽 ZIP 文件到此处，或点击选择文件</p>
					<p className="text-[10px] text-muted-foreground mt-2 font-mono">SKILL.md + atoms.json</p>
				</div>

				{pendingReplace && (
					<div className="text-[11px] bg-amber-500/10 border border-amber-500/30 rounded px-3 py-2 space-y-2">
						<div className="font-semibold">
							已有同名 skill：
							<span className="font-mono ml-1">{pendingReplace.skillName}</span>
						</div>
						<div className="text-muted-foreground">继续上传将覆盖现有版本。</div>
						<div className="flex gap-2 pt-1">
							<Button
								size="sm"
								variant="default"
								onClick={handleConfirmReplace}
								className="h-7 text-[11px] cursor-pointer"
							>
								<RefreshCw className="size-3" />
								替换
							</Button>
							<Button
								size="sm"
								variant="ghost"
								onClick={handleCancelReplace}
								className="h-7 text-[11px] cursor-pointer"
							>
								取消
							</Button>
						</div>
					</div>
				)}

				{error && <SkillErrorView error={error} onDismiss={() => setError(null)} />}

				{skills.length === 0 && !error && (
					<div className="text-[11px] text-muted-foreground space-y-2 px-1">
						<p className="font-medium text-foreground">什么是 Skill？</p>
						<p>
							一份打包好的 ZIP，里面包含 <span className="font-mono">SKILL.md</span>（业务说明 +
							工作流）和 <span className="font-mono">atoms.json</span>（DOM 操作集合）。
						</p>
						<p>
							加载并启用后，agent 在跑任务前会先读 SKILL.md 的指导，再用 atoms
							里的工具完成业务操作。
						</p>
					</div>
				)}
			</div>
		</div>
	)
}

function EnabledToggle({
	enabled,
	onEnabledChange,
}: {
	enabled: boolean
	onEnabledChange: (enabled: boolean) => void
}) {
	return (
		<label
			className={[
				'flex items-center justify-between rounded-md border p-3 cursor-pointer transition-colors',
				enabled ? 'bg-primary/5 border-primary/30' : 'bg-muted/30',
			].join(' ')}
		>
			<div className="flex-1 min-w-0">
				<div className="text-xs font-medium">{enabled ? '已启用' : '已禁用'}</div>
				<div className="text-[10px] text-muted-foreground mt-0.5">
					{enabled
						? 'Agent 跑任务时会注入所有已加载 skills 的工具集和说明'
						: 'Skills 文件保留，但当前不参与任务执行'}
				</div>
			</div>
			<Switch checked={enabled} onCheckedChange={onEnabledChange} />
		</label>
	)
}

function SkillList({
	skills,
	onUnload,
	onClearAll,
}: {
	skills: ParsedSkill[]
	onUnload: (name: string) => void
	onClearAll: () => void
}) {
	return (
		<div className="space-y-2">
			<div className="flex items-center justify-between">
				<div className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
					已加载 ({skills.length})
				</div>
				{skills.length > 1 && (
					<Button
						size="sm"
						variant="ghost"
						onClick={onClearAll}
						className="h-6 text-[10px] text-destructive hover:text-destructive cursor-pointer"
					>
						<Trash2 className="size-3" />
						全部移除
					</Button>
				)}
			</div>
			<div className="space-y-2">
				{skills.map((skill) => (
					<SkillCard
						key={skill.frontmatter.name}
						skill={skill}
						onUnload={() => onUnload(skill.frontmatter.name)}
					/>
				))}
			</div>
		</div>
	)
}

function SkillCard({ skill, onUnload }: { skill: ParsedSkill; onUnload: () => void }) {
	const fm = skill.frontmatter
	const sites = fm.sites.map((s) => s.host ?? s.hostPattern ?? s.urlContains ?? '').filter(Boolean)

	return (
		<div className="rounded-md border bg-card p-3 space-y-2">
			<div className="flex items-start justify-between gap-2">
				<div className="flex-1 min-w-0">
					<div className="flex items-center gap-1.5 flex-wrap">
						<span className="text-xs font-mono font-medium">{fm.name}</span>
						<span className="text-[10px] text-muted-foreground font-mono">v{fm.version}</span>
						{skill.origin.kind === 'zip' && (
							<span className="text-[9px] uppercase tracking-wide px-1 py-px rounded bg-muted text-muted-foreground">
								zip
							</span>
						)}
					</div>
					<p className="text-[11px] text-muted-foreground mt-1 line-clamp-2" title={fm.description}>
						{fm.description}
					</p>
				</div>
				<Button
					variant="ghost"
					size="icon-sm"
					onClick={onUnload}
					className="cursor-pointer text-destructive hover:text-destructive shrink-0"
					aria-label={`移除 ${fm.name}`}
					title={`移除 ${fm.name}`}
				>
					<Trash2 className="size-3.5" />
				</Button>
			</div>

			<div className="grid grid-cols-3 gap-1.5 text-center">
				<MiniStat label="atoms" value={skill.atoms.length} />
				<MiniStat label="macros" value={skill.macros.length} />
				<MiniStat label="states" value={skill.states.length} />
			</div>

			{sites.length > 0 && (
				<div className="flex flex-wrap gap-1">
					{sites.map((s, i) => (
						<span
							key={`${s}-${i}`}
							className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-muted text-muted-foreground"
						>
							{s}
						</span>
					))}
				</div>
			)}

			{skill.macros.length > 0 && (
				<div className="border-t pt-2 space-y-1">
					{skill.macros.slice(0, 3).map((m) => (
						<div key={m.name} className="text-[10px]">
							<span className="font-mono text-foreground">{m.name}</span>
							<span className="text-muted-foreground"> — {m.description}</span>
						</div>
					))}
					{skill.macros.length > 3 && (
						<div className="text-[10px] text-muted-foreground italic">
							… +{skill.macros.length - 3} more macros
						</div>
					)}
				</div>
			)}
		</div>
	)
}

function MiniStat({ label, value }: { label: string; value: number }) {
	return (
		<div className="rounded border p-1.5">
			<div className="text-xs font-semibold leading-tight">{value}</div>
			<div className="text-[9px] text-muted-foreground uppercase tracking-wide">{label}</div>
		</div>
	)
}

interface SkillError {
	field: string
	message: string
	issues: { path: string; message: string }[]
}

function toSkillError(err: unknown): SkillError {
	if (err instanceof SkillParseError) {
		return { field: err.field, message: err.message, issues: err.issues }
	}
	const message = err instanceof Error ? err.message : String(err)
	return { field: 'unknown', message, issues: [] }
}

function SkillErrorView({ error, onDismiss }: { error: SkillError; onDismiss: () => void }) {
	return (
		<div className="text-[11px] text-destructive bg-destructive/10 px-3 py-2 rounded border border-destructive/20 space-y-1">
			<div className="flex items-center justify-between">
				<div className="flex items-center gap-1.5 font-semibold">
					<FileJson className="size-3" />
					加载失败 ({error.field})
				</div>
				<Button
					variant="ghost"
					size="sm"
					onClick={onDismiss}
					className="h-5 text-[10px] cursor-pointer text-destructive hover:text-destructive"
				>
					关闭
				</Button>
			</div>
			<div className="font-mono whitespace-pre-wrap break-all">{error.message}</div>
			{error.issues.length > 0 && (
				<ul className="font-mono text-[10px] space-y-0.5 mt-1 pl-3 list-disc">
					{error.issues.map((iss, i) => (
						<li key={i}>
							<span className="font-semibold">{iss.path}</span>: {iss.message}
						</li>
					))}
				</ul>
			)}
		</div>
	)
}
