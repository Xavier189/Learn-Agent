/**
 * Main-world script for PageController DOM operations.
 *
 * Runs in the page's main JavaScript context (same as script injection mode),
 * which means it can detect event handlers, computed styles, and all DOM
 * properties identically to the bookmarklet/IIFE approach.
 *
 * Communication: listens for postMessage from the isolated-world content
 * script, executes PageController methods, posts results back.
 */
import { PageController } from '@page-agent/page-controller'

export default defineUnlistedScript(() => {
	const CHANNEL_REQUEST = 'PAGE_AGENT_PC_REQUEST'
	const CHANNEL_RESPONSE = 'PAGE_AGENT_PC_RESPONSE'

	let pageController: PageController | null = null

	function getPC(): PageController {
		if (!pageController) {
			pageController = new PageController({
				enableMask: false,
				viewportExpansion: -1,
			})
		}
		return pageController
	}

	const METHOD_MAP: Record<string, string> = {
		get_last_update_time: 'getLastUpdateTime',
		get_browser_state: 'getBrowserState',
		update_tree: 'updateTree',
		clean_up_highlights: 'cleanUpHighlights',
		click_element: 'clickElement',
		input_text: 'inputText',
		select_option: 'selectOption',
		scroll: 'scroll',
		scroll_horizontally: 'scrollHorizontally',
		execute_javascript: 'executeJavascript',
		get_locators_for_index: 'getLocatorsForIndex',
		get_bounding_box_for_index: 'getBoundingBoxForIndex',
		click_by_locators: 'clickByLocators',
		input_text_by_locators: 'inputTextByLocators',
		select_option_by_locators: 'selectOptionByLocators',
		find_element_by_locators: 'findElementByLocators',
		clear_trajectory: 'clearTrajectory',
		announce_macro_boundary: 'announceMacroBoundary',
		set_mask_mode: 'setMaskMode',
	}

	window.addEventListener('message', async (e) => {
		if (e.source !== window) return
		const data = e.data
		if (typeof data !== 'object' || data === null) return
		if (data.channel !== CHANNEL_REQUEST) return

		const { id, action, payload } = data

		try {
			const pc = getPC() as any
			const methodName = METHOD_MAP[action] || action

			if (typeof pc[methodName] !== 'function') {
				postResult(id, { success: false, error: `Unknown action: ${action}` })
				return
			}

			const result = await pc[methodName](...(payload || []))
			postResult(id, result)
		} catch (error) {
			postResult(id, {
				success: false,
				error: error instanceof Error ? error.message : String(error),
			})
		}
	})

	function postResult(id: number, result: any) {
		window.postMessage(
			{
				channel: CHANNEL_RESPONSE,
				id,
				result,
			},
			'*'
		)
	}

	// Signal that the main-world PageController is ready
	window.postMessage({ channel: CHANNEL_RESPONSE, id: 0, result: { ready: true } }, '*')
})
