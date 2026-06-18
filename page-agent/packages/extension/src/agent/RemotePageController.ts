import type { BrowserState } from '@page-agent/page-controller'

import type { TabsController } from './TabsController'

const PREFIX = '[RemotePageController]'

const debug = console.debug.bind(console, `\x1b[90m${PREFIX}\x1b[0m`)

function sendMessage(
	message: {
		type: 'PAGE_CONTROL'
		action: string
		targetTabId: number
		payload?: any
	},
	retries = 3,
	delayMs = 500
): Promise<any> {
	return chrome.runtime.sendMessage(message).catch((error) => {
		const msg = error instanceof Error ? error.message : String(error)
		// Content script not yet injected — retry after a short delay
		if (retries > 0 && msg.includes('Receiving end does not exist')) {
			debug(`Content script not ready, retrying (${retries} left)...`, message.action)
			return new Promise((resolve) =>
				setTimeout(() => resolve(sendMessage(message, retries - 1, delayMs)), delayMs)
			)
		}
		console.error(PREFIX, message.action, error)
		return { success: false, message: msg }
	})
}

/**
 * Agent side page controller.
 * - live in the agent env (extension page or content script)
 * - communicates with remote PageController via sw
 */
export class RemotePageController {
	tabsController: TabsController

	constructor(tabsController: TabsController) {
		this.tabsController = tabsController
	}

	get currentTabId(): number | null {
		return this.tabsController.currentTabId
	}

	private async getCurrentUrl(): Promise<string> {
		if (!this.currentTabId) return ''
		const { url } = await this.tabsController.getTabInfo(this.currentTabId)
		return url || ''
	}

	private async getCurrentTitle(): Promise<string> {
		if (!this.currentTabId) return ''
		const { title } = await this.tabsController.getTabInfo(this.currentTabId)
		return title || ''
	}

	async getLastUpdateTime(): Promise<number> {
		if (!this.currentTabId) throw new Error('tabsController not initialized.')
		return sendMessage({
			type: 'PAGE_CONTROL',
			action: 'get_last_update_time',
			targetTabId: this.currentTabId,
		})
	}

	async getBrowserState(): Promise<BrowserState> {
		let browserState: BrowserState
		debug('getBrowserState', this.currentTabId)

		const currentUrl = await this.getCurrentUrl()
		const currentTitle = await this.getCurrentTitle()

		if (!this.currentTabId || !isContentScriptAllowed(currentUrl)) {
			browserState = {
				url: currentUrl,
				title: currentTitle,
				header: '',
				content: '(empty page. either current page is not readable or not loaded yet.)',
				footer: '',
			}
		} else {
			browserState = await sendMessage({
				type: 'PAGE_CONTROL',
				action: 'get_browser_state',
				targetTabId: this.currentTabId,
			})
		}

		const sum = await this.tabsController.summarizeTabs()
		browserState.header = sum + '\n\n' + (browserState.header || '')

		debug('getBrowserState: success', this.currentTabId, browserState)

		return browserState
	}

	async updateTree(): Promise<void> {
		if (!this.currentTabId || !isContentScriptAllowed(await this.getCurrentUrl())) {
			return
		}

		await sendMessage({
			type: 'PAGE_CONTROL',
			action: 'update_tree',
			targetTabId: this.currentTabId,
		})
	}

	async cleanUpHighlights(): Promise<void> {
		if (!this.currentTabId || !isContentScriptAllowed(await this.getCurrentUrl())) {
			return
		}

		await sendMessage({
			type: 'PAGE_CONTROL',
			action: 'clean_up_highlights',
			targetTabId: this.currentTabId,
		})
	}

	async clickElement(...args: any[]): Promise<DomActionReturn> {
		const res = await this.remoteCallDomAction('click_element', args)
		// @note may cause page navigation, wait for 1 second to ensure the page loading started
		await new Promise((resolve) => setTimeout(resolve, 1000))
		return res
	}

	async inputText(...args: any[]): Promise<DomActionReturn> {
		return this.remoteCallDomAction('input_text', args)
	}

	async selectOption(...args: any[]): Promise<DomActionReturn> {
		return this.remoteCallDomAction('select_option', args)
	}

	async scroll(...args: any[]): Promise<DomActionReturn> {
		return this.remoteCallDomAction('scroll', args)
	}

	async scrollHorizontally(...args: any[]): Promise<DomActionReturn> {
		return this.remoteCallDomAction('scroll_horizontally', args)
	}

	async executeJavascript(...args: any[]): Promise<DomActionReturn> {
		return this.remoteCallDomAction('execute_javascript', args)
	}

	// --- Locator-based methods (for Explorer / executor toolsets) ---

	async getLocatorsForIndex(...args: any[]): Promise<any> {
		return this.remoteCallDomAction('get_locators_for_index', args)
	}

	async clickByLocators(...args: any[]): Promise<DomActionReturn> {
		const res = await this.remoteCallDomAction('click_by_locators', args)
		await new Promise((resolve) => setTimeout(resolve, 1000))
		return res
	}

	async inputTextByLocators(...args: any[]): Promise<DomActionReturn> {
		return this.remoteCallDomAction('input_text_by_locators', args)
	}

	async selectOptionByLocators(...args: any[]): Promise<DomActionReturn> {
		return this.remoteCallDomAction('select_option_by_locators', args)
	}

	async findElementByLocators(...args: any[]): Promise<any> {
		return this.remoteCallDomAction('find_element_by_locators', args)
	}

	async getBoundingBoxForIndex(...args: any[]): Promise<any> {
		return this.remoteCallDomAction('get_bounding_box_for_index', args)
	}

	// --- Mask trajectory / macro / mode notifications ---
	//
	// These cross worlds via window CustomEvents inside the page. The sidepanel
	// has no shared window, so it must hop through the bridge: sidepanel →
	// background → content script → main world, where the dispatch happens
	// next to the SimulatorMask listening for it.

	async clearTrajectory(): Promise<void> {
		if (!this.currentTabId || !isContentScriptAllowed(await this.getCurrentUrl())) return
		await sendMessage({
			type: 'PAGE_CONTROL',
			action: 'clear_trajectory',
			targetTabId: this.currentTabId,
		})
	}

	async announceMacroBoundary(name: string, phase: 'begin' | 'end'): Promise<void> {
		if (!this.currentTabId || !isContentScriptAllowed(await this.getCurrentUrl())) return
		await sendMessage({
			type: 'PAGE_CONTROL',
			action: 'announce_macro_boundary',
			targetTabId: this.currentTabId,
			payload: [name, phase],
		})
	}

	async setMaskMode(mode: 'agent' | 'explorer'): Promise<void> {
		if (!this.currentTabId || !isContentScriptAllowed(await this.getCurrentUrl())) return
		await sendMessage({
			type: 'PAGE_CONTROL',
			action: 'set_mask_mode',
			targetTabId: this.currentTabId,
			payload: [mode],
		})
	}

	/** @note Managed by content script via storage polling. */
	async showMask(): Promise<void> {}
	/** @note Managed by content script via storage polling. */
	async hideMask(): Promise<void> {}
	/** @note Managed by content script via storage polling. */
	dispose(): void {}

	async captureScreenshot(): Promise<string | null> {
		try {
			const response = await chrome.runtime.sendMessage({ type: 'CAPTURE_SCREENSHOT' })
			return response?.success ? response.dataUrl : null
		} catch (error) {
			console.error(PREFIX, 'captureScreenshot failed', error)
			return null
		}
	}

	private async remoteCallDomAction(action: string, payload: any[]): Promise<DomActionReturn> {
		if (!this.currentTabId) {
			return { success: false, message: 'RemotePageController not initialized.' }
		}

		if (!isContentScriptAllowed(await this.getCurrentUrl())) {
			return {
				success: false,
				message:
					'Operation not allowed on this page. Use open_new_tab to navigate to a web page first.',
			}
		}

		return sendMessage({
			type: 'PAGE_CONTROL',
			action: action,
			targetTabId: this.currentTabId!,
			payload,
		})
	}
}

interface DomActionReturn {
	success: boolean
	message: string
}

/**
 * Check if a URL can run content scripts.
 */
export function isContentScriptAllowed(url: string | undefined): boolean {
	if (!url) return false

	const restrictedPatterns = [
		/^chrome:\/\//,
		/^chrome-extension:\/\//,
		/^about:/,
		/^edge:\/\//,
		/^brave:\/\//,
		/^opera:\/\//,
		/^vivaldi:\/\//,
		/^file:\/\//,
		/^view-source:/,
		/^devtools:\/\//,
	]

	return !restrictedPatterns.some((pattern) => pattern.test(url))
}
