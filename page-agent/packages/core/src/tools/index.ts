/**
 * Internal tools for PageAgent.
 * @note Adapted from browser-use
 */
import * as z from 'zod/v4'

import type { PageAgentCore } from '../PageAgentCore'
import { waitFor } from '../utils'

/**
 * Internal tool definition that has access to PageAgent `this` context
 */
export interface PageAgentTool<TParams = any> {
	// name: string
	description: string
	inputSchema: z.ZodType<TParams>
	execute: (this: PageAgentCore, args: TParams) => Promise<string>
}

export function tool<TParams>(options: PageAgentTool<TParams>): PageAgentTool<TParams> {
	return options
}

/**
 * Internal tools for PageAgent.
 * Note: Using any to allow different parameter types for each tool
 */
export const tools = new Map<string, PageAgentTool>()

tools.set(
	'done',
	tool({
		description:
			'Complete task. Text is your final response to the user — keep it concise unless the user explicitly asks for detail.',
		inputSchema: z.object({
			text: z.string(),
			success: z.boolean().default(true),
		}),
		execute: async function (this: PageAgentCore, input) {
			// @note main loop will handle this one
			return Promise.resolve('Task completed')
		},
	})
)

tools.set(
	'wait',
	tool({
		description: 'Wait for x seconds. Can be used to wait until the page or data is fully loaded.',
		inputSchema: z.object({
			seconds: z.number().min(1).max(10).default(1),
		}),
		execute: async function (this: PageAgentCore, input) {
			// try to subtract LLM calling time from the actual wait time
			const lastTimeUpdate = await this.pageController.getLastUpdateTime()
			const actualWaitTime = Math.max(0, input.seconds - (Date.now() - lastTimeUpdate) / 1000)
			console.log(`actualWaitTime: ${actualWaitTime} seconds`)
			await waitFor(actualWaitTime)

			return `✅ Waited for ${input.seconds} seconds.`
		},
	})
)

tools.set(
	'ask_user',
	tool({
		description:
			'Ask the user a question and wait for their answer. Use this if you need more information or clarification.',
		inputSchema: z.object({
			question: z.string(),
		}),
		execute: async function (this: PageAgentCore, input) {
			if (!this.onAskUser) {
				throw new Error('ask_user tool requires onAskUser callback to be set')
			}
			const answer = await this.onAskUser(input.question)
			return `User answered: ${answer}`
		},
	})
)

tools.set(
	'click_element_by_index',
	tool({
		description: 'Click element by index',
		inputSchema: z.object({
			index: z.int().min(0),
		}),
		execute: async function (this: PageAgentCore, input) {
			const result = await this.pageController.clickElement(input.index)
			return result.message
		},
	})
)

tools.set(
	'input_text',
	tool({
		description: 'Click and type text into an interactive input element',
		inputSchema: z.object({
			index: z.int().min(0),
			text: z.string(),
		}),
		execute: async function (this: PageAgentCore, input) {
			const result = await this.pageController.inputText(input.index, input.text)
			return result.message
		},
	})
)

tools.set(
	'select_dropdown_option',
	tool({
		description:
			'Select dropdown option for interactive element index by the text of the option you want to select',
		inputSchema: z.object({
			index: z.int().min(0),
			text: z.string(),
		}),
		execute: async function (this: PageAgentCore, input) {
			const result = await this.pageController.selectOption(input.index, input.text)
			return result.message
		},
	})
)

/**
 * @note Reference from browser-use
 */
tools.set(
	'scroll',
	tool({
		description:
			'Scroll vertically. Without index: scrolls the document. With index: scrolls the container at that index (or its nearest scrollable ancestor). Use index of a data-scrollable element to scroll a specific area.',
		inputSchema: z.object({
			down: z.boolean().default(true),
			num_pages: z.number().min(0).max(10).optional().default(0.1),
			pixels: z.number().int().min(0).optional(),
			index: z.number().int().min(0).optional(),
		}),
		execute: async function (this: PageAgentCore, input) {
			const result = await this.pageController.scroll({
				...input,
				numPages: input.num_pages,
			})
			return result.message
		},
	})
)

/**
 * @todo Tables need a dedicated parser to extract structured data. This tool is useless.
 */
tools.set(
	'scroll_horizontally',
	tool({
		description:
			'Scroll horizontally. Without index: scrolls the document. With index: scrolls the container at that index (or its nearest scrollable ancestor). Use index of a data-scrollable element to scroll a specific area.',
		inputSchema: z.object({
			right: z.boolean().default(true),
			pixels: z.number().int().min(0),
			index: z.number().int().min(0).optional(),
		}),
		execute: async function (this: PageAgentCore, input) {
			const result = await this.pageController.scrollHorizontally(input)
			return result.message
		},
	})
)

tools.set(
	'execute_javascript',
	tool({
		description:
			'Execute JavaScript code on the current page. Supports async/await syntax. Use with caution!',
		inputSchema: z.object({
			script: z.string(),
		}),
		execute: async function (this: PageAgentCore, input) {
			const result = await this.pageController.executeJavascript(input.script)
			return result.message
		},
	})
)

// @todo send_keys
// @todo upload_file
// @todo go_back
// @todo extract_structured_data

// ==================== Captcha Recognition Tool ====================

function sendToContentScript(action: string): Promise<void> {
	return new Promise((resolve, reject) => {
		chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
			if (chrome.runtime.lastError || !tabs[0]?.id) {
				reject(new Error(chrome.runtime.lastError?.message || 'No active tab'))
				return
			}
			chrome.tabs.sendMessage(tabs[0].id, { type: 'PAGE_CONTROL', action }, (response) => {
				if (chrome.runtime.lastError) {
					reject(new Error(chrome.runtime.lastError.message))
					return
				}
				resolve()
			})
		})
	})
}

function requestScreenshot(): Promise<string> {
	return new Promise((resolve, reject) => {
		chrome.runtime.sendMessage({ type: 'CAPTURE_SCREENSHOT' }, (response) => {
			if (chrome.runtime.lastError) {
				reject(new Error(chrome.runtime.lastError.message))
				return
			}
			if (response && response.success) {
				resolve(response.dataUrl.split(',')[1])
			} else {
				reject(new Error(response?.error || 'Failed to capture screenshot'))
			}
		})
	})
}

/**
 * Capture the entire viewport as base64 image
 * Returns { clean, withMarkers } — clean version has highlights hidden
 */
async function captureViewportAsImage(): Promise<{ clean: string; withMarkers: string }> {
	if (typeof chrome === 'undefined' || !chrome.runtime || !chrome.runtime.sendMessage) {
		throw new Error('Screenshot requires extension context')
	}

	// 1. Screenshot with markers
	const withMarkers = await requestScreenshot()

	// 2. Hide markers via content script, wait for re-render, screenshot clean
	await sendToContentScript('hide_highlights')
	await new Promise((r) => setTimeout(r, 300))
	const clean = await requestScreenshot()

	// 3. Restore markers via content script
	await sendToContentScript('show_highlights')

	return { clean, withMarkers }
}

/**
 * Call vision model API to recognize captcha from full page screenshot
 */
async function recognizeCaptchaFromScreenshot(
	imageBase64: string,
	config: { apiKey: string; baseURL: string; model: string }
): Promise<string> {
	const baseURL = config.baseURL.replace(/\/+$/, '')
	const response = await fetch(`${baseURL}/chat/completions`, {
		method: 'POST',
		headers: {
			'Content-Type': 'application/json',
			Authorization: `Bearer ${config.apiKey}`,
		},
		body: JSON.stringify({
			model: config.model,
			max_tokens: 4096,
			messages: [
				{
					role: 'user',
					content: [
						{
							type: 'text',
							text:
								'图片中包含一个验证码。请仅返回验证码的最终答案，不要任何解释、不要标点、不要前后缀。规则：\n' +
								'1) 字符验证码（字母/数字混合）：原样输出（保留大小写）。\n' +
								"2) 算式验证码（如 '9+4=?' 或 '2 × 3='）：返回计算结果（如 '13' 或 '6'）。\n" +
								'3) 中文/英文文字描述题：返回最简短的答案。\n' +
								'如果图片里有多处文字，仅识别看起来像验证码的那一处。',
						},
						{
							type: 'image_url',
							image_url: {
								url: `data:image/png;base64,${imageBase64}`,
							},
						},
					],
				},
			],
		}),
	})

	if (!response.ok) {
		throw new Error(`Vision API error: ${response.status}`)
	}

	const result = await response.json()
	return result.choices[0].message.content.trim()
}

/**
 * Solve captcha tool - captures full page and uses vision model to find and recognize captcha
 */
tools.set(
	'solve_captcha',
	tool({
		description:
			'Recognize captcha text from the current page screenshot, fill it into the specified input field, and click the submit button. You must provide both the captcha input field index and the submit button index. This tool handles the entire captcha flow in one step to avoid captcha expiration.',
		inputSchema: z.object({
			fill_index: z
				.number()
				.int()
				.min(0)
				.describe('The index of the captcha input field to fill the recognized text into'),
			submit_index: z
				.number()
				.int()
				.min(0)
				.describe('The index of the login/submit button to click after filling the captcha'),
		}),
		execute: async function (this: PageAgentCore, input) {
			try {
				// 1. Capture full page screenshot (clean, without markers)
				const { clean } = await captureViewportAsImage()

				// 2. Get vision model config from .env (separate from agent's LLM config)
				const config = {
					apiKey: import.meta.env?.LLM_API_KEY || '',
					baseURL: import.meta.env?.LLM_BASE_URL || '',
					model: import.meta.env?.LLM_MODEL_NAME || '',
				}

				if (!config.apiKey || !config.baseURL) {
					return '❌ Vision API not configured. Please set apiKey and baseURL in extension settings.'
				}

				// 3. Call vision model to recognize captcha
				const captchaText = await recognizeCaptchaFromScreenshot(clean, config)

				if (captchaText === 'NO_CAPTCHA') {
					return '❌ No captcha found on the page'
				}

				// 4. Fill the recognized text into the specified input field
				const fillResult = await this.pageController.inputText(input.fill_index, captchaText)

				if (!fillResult.success) {
					return `❌ Captcha recognized but failed to fill into input field: ${fillResult.message}`
				}

				// 5. Click the submit button immediately
				const clickResult = await this.pageController.clickElement(input.submit_index)

				if (!clickResult.success) {
					return `✅ Captcha filled but failed to click submit button: ${clickResult.message}`
				}

				return `✅ Captcha recognized and filled, login button clicked.`
			} catch (error) {
				const message = error instanceof Error ? error.message : String(error)
				return `❌ Failed to recognize captcha: ${message}`
			}
		},
	})
)
