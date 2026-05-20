/**
 * Copyright (C) 2025 Alibaba Group Holding Limited
 * All rights reserved.
 *
 * Explorer — a thin wrapper that configures PageAgentCore for recording mode
 * and exposes the resulting manifest.
 *
 * Usage:
 *   const explorer = new Explorer({
 *     site: 'yxka-open.jd.com/outbound-call',
 *     llm: { model, apiKey, baseURL },
 *   })
 *   await explorer.agent.run({ task: 'Follow my instructions to explore the page' })
 *   const manifest = explorer.buildManifest()
 *   // manifest is a ToolSetManifest ready to be JSON.stringified and stored
 */
import { PageAgentCore, type PageAgentCoreConfig, type PageAgentTool } from '@page-agent/core'
import { type ToolSetManifest, parseManifest } from '@page-agent/toolset'

import { EXPLORER_SYSTEM_PROMPT } from './prompt'
import { type RecordedAtom, Recorder, type RecorderOptions } from './recorder'
import { buildExplorerTools } from './tools'

export interface ExplorerOptions extends Omit<PageAgentCoreConfig, 'customTools' | 'instructions'> {
	/** Stable identifier for the site being explored */
	site: string
	/** Human-readable description stored in the manifest */
	siteDescription?: string
	/**
	 * Additional custom tools merged AFTER explorer's overrides. Use to add
	 * project-specific helpers — do not override explorer's meta-tools.
	 */
	customTools?: Record<string, PageAgentTool | null>
	/**
	 * Additional system instructions appended after the explorer prompt.
	 * Use for site-specific guidance ("the login button is in the top-right").
	 */
	extraSystemInstructions?: string
}

export class Explorer {
	readonly recorder: Recorder
	readonly agent: PageAgentCore

	constructor(options: ExplorerOptions) {
		const { site, siteDescription, customTools, extraSystemInstructions, ...agentConfig } = options

		this.recorder = new Recorder({
			site,
			description: siteDescription,
		} satisfies RecorderOptions)

		const explorerTools = buildExplorerTools(this.recorder)

		const mergedTools: Record<string, PageAgentTool | null> = {
			...explorerTools,
			...(customTools ?? {}),
		}

		const systemPrompt = extraSystemInstructions
			? `${EXPLORER_SYSTEM_PROMPT}\n\n---\n\nSITE-SPECIFIC GUIDANCE:\n\n${extraSystemInstructions}`
			: EXPLORER_SYSTEM_PROMPT

		this.agent = new PageAgentCore({
			...agentConfig,
			customTools: mergedTools,
			instructions: {
				system: systemPrompt,
			},
		})
	}

	/**
	 * Freeze the current recording into a ToolSetManifest. Runs schema
	 * validation — throws on malformed data (e.g. dangling atom references).
	 */
	buildManifest(version = '0.1.0'): ToolSetManifest {
		const raw = this.recorder.buildManifest(version)
		return parseManifest(raw)
	}

	/** Raw recorded atoms — useful for debugging / replay */
	getAtoms(): RecordedAtom[] {
		return this.recorder.getAtoms()
	}

	/**
	 * Trigger a browser file download of the manifest as JSON. Browser-only.
	 */
	downloadManifest(version = '0.1.0', filename?: string): void {
		if (typeof window === 'undefined' || !('document' in window)) {
			throw new Error('downloadManifest requires a browser environment')
		}
		const manifest = this.buildManifest(version)
		const json = JSON.stringify(manifest, null, 2)
		const blob = new Blob([json], { type: 'application/json' })
		const url = URL.createObjectURL(blob)
		const a = document.createElement('a')
		a.href = url
		a.download = filename ?? `toolset-${slug(this.recorder.site)}-v${version}.json`
		a.click()
		URL.revokeObjectURL(url)
	}
}

function slug(s: string): string {
	return s.replace(/[^a-zA-Z0-9]+/g, '-').replace(/^-+|-+$/g, '')
}
