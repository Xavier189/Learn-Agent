/**
 * Content script bridge for RemotePageController.
 *
 * Runs in the ISOLATED world. Does NOT create a PageController itself.
 * Instead, it injects a main-world script (`page-controller-main.ts`) that
 * runs PageController in the page's JS context — identical to script
 * injection mode. Communication is via window.postMessage.
 *
 * This solves the core issue: isolated-world content scripts cannot detect
 * JS-set event handlers (element.onclick) or certain dynamic styles, causing
 * elements like <img> buttons to be missed during DOM extraction.
 */
import { PageController } from '@page-agent/page-controller'

const CHANNEL_REQUEST = 'PAGE_AGENT_PC_REQUEST'
const CHANNEL_RESPONSE = 'PAGE_AGENT_PC_RESPONSE'

let requestId = 0
const pendingRequests = new Map<number, { resolve: (v: any) => void; reject: (e: any) => void }>()

function sendToMainWorld(action: string, payload?: any[]): Promise<any> {
	return new Promise((resolve, reject) => {
		const id = ++requestId
		pendingRequests.set(id, { resolve, reject })
		window.postMessage({ channel: CHANNEL_REQUEST, id, action, payload }, '*')

		setTimeout(() => {
			if (pendingRequests.has(id)) {
				pendingRequests.delete(id)
				reject(new Error(`[PageController bridge] Timeout for action: ${action}`))
			}
		}, 30_000)
	})
}

window.addEventListener('message', (e) => {
	if (e.source !== window) return
	const data = e.data
	if (typeof data !== 'object' || data === null) return
	if (data.channel !== CHANNEL_RESPONSE) return

	const { id, result } = data
	if (id === 0) return // ready signal, ignore

	const pending = pendingRequests.get(id)
	if (pending) {
		pendingRequests.delete(id)
		pending.resolve(result)
	}
})

/**
 * Mask is managed separately in the isolated world because it needs to
 * respond to chrome.storage polling (agent heartbeat). The mask DOM is
 * injected by the isolated world content script — it doesn't need main
 * world access.
 */
let maskController: PageController | null = null

function getMaskController(): PageController {
	if (!maskController) {
		maskController = new PageController({ enableMask: true, viewportExpansion: -1 })
	}
	return maskController
}

export function initPageController() {
	let mainWorldReady = false
	let intervalID: number | null = null

	const myTabIdPromise = chrome.runtime
		.sendMessage({ type: 'PAGE_CONTROL', action: 'get_my_tab_id' })
		.then((response) => {
			return (response as { tabId: number | null }).tabId
		})
		.catch((error) => {
			console.error('[RemotePageController.ContentScript]: Failed to get my tab id', error)
			return null
		})

	// Inject the main-world script that runs PageController
	injectMainWorldScript()

	// Listen for ready signal
	const readyHandler = (e: MessageEvent) => {
		if (e.source !== window) return
		const data = e.data
		if (data?.channel === CHANNEL_RESPONSE && data?.id === 0 && data?.result?.ready) {
			mainWorldReady = true
			window.removeEventListener('message', readyHandler)
		}
	}
	window.addEventListener('message', readyHandler)

	// Mask polling (same as before — runs in isolated world)
	intervalID = window.setInterval(async () => {
		const agentHeartbeat = (await chrome.storage.local.get('agentHeartbeat')).agentHeartbeat
		const now = Date.now()
		const agentInTouch = typeof agentHeartbeat === 'number' && now - agentHeartbeat < 2_000

		const isAgentRunning = (await chrome.storage.local.get('isAgentRunning')).isAgentRunning
		const currentTabId = (await chrome.storage.local.get('currentTabId')).currentTabId

		const shouldShowMask = isAgentRunning && agentInTouch && currentTabId === (await myTabIdPromise)

		if (shouldShowMask) {
			const mc = getMaskController()
			mc.initMask()
			await mc.showMask()
		} else {
			if (maskController) {
				maskController.hideMask()
				maskController.cleanUpHighlights()
			}
		}

		if (!isAgentRunning && agentInTouch) {
			if (maskController) {
				maskController.dispose()
				maskController = null
			}
		}
	}, 500)

	// Handle PAGE_CONTROL messages from background/sidepanel
	chrome.runtime.onMessage.addListener((message, sender, sendResponse): true | undefined => {
		if (message.type !== 'PAGE_CONTROL') return

		const { action, payload } = message

		if (action === 'get_my_tab_id') return // handled above

		// Handle highlight visibility directly (don't forward to main world)
		if (action === 'hide_highlights') {
			const container = document.getElementById('playwright-highlight-container')
			if (container) container.style.display = 'none'
			document.querySelectorAll('[data-page-agent-ignore]').forEach((el) => {
				;(el as HTMLElement).style.display = 'none'
			})
			sendResponse({ success: true })
			return true
		}

		if (action === 'show_highlights') {
			const container = document.getElementById('playwright-highlight-container')
			if (container) container.style.display = ''
			document.querySelectorAll('[data-page-agent-ignore]').forEach((el) => {
				;(el as HTMLElement).style.display = ''
			})
			sendResponse({ success: true })
			return true
		}

		// Forward to main world
		sendToMainWorld(action, payload || [])
			.then((result: any) => sendResponse(result))
			.catch((error: any) =>
				sendResponse({
					success: false,
					error: error instanceof Error ? error.message : String(error),
				})
			)

		return true // async response
	})
}

function injectMainWorldScript() {
	const script = document.createElement('script')
	script.src = chrome.runtime.getURL('/page-controller-main.js')
	script.onload = () => script.remove()
	;(document.head || document.documentElement).appendChild(script)
}
