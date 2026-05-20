/**
 * Copyright (C) 2025 Alibaba Group Holding Limited
 * All rights reserved.
 *
 * Stable locator extraction and resolution.
 *
 * PageAgent identifies elements by highlightIndex, which is re-assigned every
 * updateTree() call and is therefore not stable across runs. For recording and
 * replay we need locators that survive page reloads and minor DOM changes.
 *
 * Three locator types are produced, used in descending priority at resolution
 * time:
 *   - xpath: precise, survives class/attribute tweaks but not structural moves
 *   - css:   shorter, readable, breaks if classes change
 *   - anchor: semantic (text/aria-label/role). Most robust to visual redesigns
 *             but ambiguous when multiple elements share the same label.
 */

export type LocatorType = 'xpath' | 'css' | 'anchor'

export interface XPathLocator {
	type: 'xpath'
	value: string
	priority: number
}

export interface CssLocator {
	type: 'css'
	value: string
	priority: number
}

/**
 * Anchor locator targets an element by a human-readable signal.
 * `nearbySelector` narrows the search when the text/label alone is ambiguous
 * (e.g. "Confirm" buttons inside a specific dialog).
 */
export interface AnchorLocator {
	type: 'anchor'
	value: {
		text?: string
		role?: string
		ariaLabel?: string
		tagName?: string
		nearbySelector?: string
	}
	priority: number
}

export type Locator = XPathLocator | CssLocator | AnchorLocator

const DEFAULT_PRIORITY = {
	xpath: 1,
	css: 2,
	anchor: 3,
} as const

/**
 * Generate a full xpath to the element, using tag + indexed position.
 * Matches the browser-use reference implementation so that downstream tools
 * expecting that format keep working.
 */
export function getXPath(element: Element): string {
	if (!element || !(element instanceof Element)) return ''

	const segments: string[] = []
	let current: Element | null = element

	while (current && current.nodeType === Node.ELEMENT_NODE) {
		if (current === document.documentElement) {
			segments.unshift('html')
			break
		}

		const parent: HTMLElement | null = current.parentElement
		if (!parent) break

		const tag = current.tagName.toLowerCase()
		const siblings = Array.from(parent.children) as Element[]

		// Count position among same-tag siblings
		let index = 1
		for (const sibling of siblings) {
			if (sibling === current) break
			if (sibling.tagName.toLowerCase() === tag) index++
		}

		// Only include index when necessary (more than one same-tag sibling)
		const sameTagCount = siblings.filter((s) => s.tagName.toLowerCase() === tag).length
		segments.unshift(sameTagCount > 1 ? `${tag}[${index}]` : tag)

		current = parent
	}

	return '/' + segments.join('/')
}

/**
 * Generate a short css selector. Prefers `id`, falls back to
 * tag + stable-looking classes, then to nth-of-type positioning.
 *
 * Classes that look auto-generated (hashed, long digits, leading numerics)
 * are skipped because they rot quickly.
 */
export function getCssSelector(element: Element): string {
	if (!element || !(element instanceof Element)) return ''

	if (element.id && isStableId(element.id)) {
		return `#${cssEscape(element.id)}`
	}

	const segments: string[] = []
	let current: Element | null = element

	while (current && current.nodeType === Node.ELEMENT_NODE) {
		if (current === document.documentElement) {
			segments.unshift('html')
			break
		}

		const tag = current.tagName.toLowerCase()

		if (current.id && isStableId(current.id)) {
			segments.unshift(`${tag}#${cssEscape(current.id)}`)
			break
		}

		const stableClasses = Array.from(current.classList).filter(isStableClass)
		if (stableClasses.length > 0) {
			segments.unshift(`${tag}.${stableClasses.map(cssEscape).join('.')}`)
		} else {
			// Fall back to nth-of-type
			const parent = current.parentElement
			if (parent) {
				const siblings = Array.from(parent.children) as Element[]
				const sameTagSiblings = siblings.filter((s) => s.tagName.toLowerCase() === tag)
				if (sameTagSiblings.length > 1) {
					const idx = sameTagSiblings.indexOf(current) + 1
					segments.unshift(`${tag}:nth-of-type(${idx})`)
				} else {
					segments.unshift(tag)
				}
			} else {
				segments.unshift(tag)
			}
		}

		current = current.parentElement
	}

	return segments.join(' > ')
}

/**
 * Build an anchor locator from the most informative human-readable signals
 * on the element. Prefers aria-label → role → visible text.
 *
 * Returns null when the element has no usable anchor signals — callers should
 * then rely on xpath/css.
 */
export function getAnchorLocator(element: Element): AnchorLocator | null {
	if (!element || !(element instanceof Element)) return null

	const tagName = element.tagName.toLowerCase()
	const ariaLabel = element.getAttribute('aria-label') || undefined
	const role = element.getAttribute('role') || undefined
	const text = getVisibleText(element)

	if (!ariaLabel && !role && !text) return null

	return {
		type: 'anchor',
		priority: DEFAULT_PRIORITY.anchor,
		value: {
			tagName,
			ariaLabel,
			role,
			text,
		},
	}
}

/**
 * Produce all three locator types for an element, sorted by priority.
 * Any locator that cannot be produced (e.g. no anchor signals) is omitted.
 */
export function getLocators(element: Element): Locator[] {
	const locators: Locator[] = []

	const xpath = getXPath(element)
	if (xpath) {
		locators.push({ type: 'xpath', value: xpath, priority: DEFAULT_PRIORITY.xpath })
	}

	const css = getCssSelector(element)
	if (css) {
		locators.push({ type: 'css', value: css, priority: DEFAULT_PRIORITY.css })
	}

	const anchor = getAnchorLocator(element)
	if (anchor) locators.push(anchor)

	return locators.sort((a, b) => a.priority - b.priority)
}

export interface ResolveOptions {
	/** Scope the search — useful when the same label appears across the page */
	root?: Document | Element
}

/**
 * Resolve a locator to an element in the current DOM. Returns null if nothing
 * matches. Does not throw — callers decide how to handle a miss (fallback to
 * next locator, surface an error, etc.).
 */
export function resolveLocator(locator: Locator, options: ResolveOptions = {}): HTMLElement | null {
	switch (locator.type) {
		case 'xpath':
			return resolveXPath(locator.value, options.root)
		case 'css':
			return resolveCss(locator.value, options.root)
		case 'anchor':
			return resolveAnchor(locator.value, options.root)
	}
}

/**
 * Try a list of locators in order until one resolves. Use for the standard
 * xpath → css → anchor fallback at execution time.
 */
export function resolveLocators(
	locators: Locator[],
	options: ResolveOptions = {}
): { element: HTMLElement; matched: Locator } | null {
	const sorted = [...locators].sort((a, b) => a.priority - b.priority)
	for (const loc of sorted) {
		const el = resolveLocator(loc, options)
		if (el) return { element: el, matched: loc }
	}
	return null
}

// ---- Internals ----

function resolveXPath(xpath: string, root?: Document | Element): HTMLElement | null {
	const doc = root instanceof Document ? root : document
	const contextNode = root instanceof Element ? root : doc
	try {
		const result = doc.evaluate(xpath, contextNode, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null)
		const node = result.singleNodeValue
		return node instanceof HTMLElement ? node : null
	} catch {
		return null
	}
}

function resolveCss(selector: string, root?: Document | Element): HTMLElement | null {
	try {
		const scope = root ?? document
		const el = scope.querySelector(selector)
		return el instanceof HTMLElement ? el : null
	} catch {
		return null
	}
}

function resolveAnchor(
	anchor: AnchorLocator['value'],
	root?: Document | Element
): HTMLElement | null {
	const scope: Element = root instanceof Element ? root : document.body

	const base = anchor.tagName ?? '*'
	if (anchor.nearbySelector) {
		const near = scope.querySelector(anchor.nearbySelector)
		if (near) return resolveAnchorIn(near, anchor, base)
	}
	return resolveAnchorIn(scope, anchor, base)
}

function resolveAnchorIn(
	scope: Element,
	anchor: AnchorLocator['value'],
	tagSelector: string
): HTMLElement | null {
	const candidates = Array.from(scope.querySelectorAll(tagSelector)) as HTMLElement[]

	const scored = candidates
		.map((el) => ({ el, score: scoreAnchor(el, anchor) }))
		.filter((s) => s.score > 0)
		.sort((a, b) => b.score - a.score)

	return scored[0]?.el ?? null
}

function scoreAnchor(el: HTMLElement, anchor: AnchorLocator['value']): number {
	let score = 0

	if (anchor.ariaLabel) {
		const actual = el.getAttribute('aria-label')
		if (actual === anchor.ariaLabel) score += 10
	}
	if (anchor.role) {
		const actual = el.getAttribute('role')
		if (actual === anchor.role) score += 3
	}
	if (anchor.text) {
		const actual = getVisibleText(el)
		if (actual === anchor.text) score += 8
		else if (actual && actual.includes(anchor.text)) score += 4
	}

	if (!isElementVisible(el)) score = Math.max(0, score - 5)

	return score
}

function getVisibleText(el: Element): string {
	const raw = (el as HTMLElement).innerText ?? el.textContent ?? ''
	return raw.trim().replace(/\s+/g, ' ').slice(0, 120)
}

function isElementVisible(el: HTMLElement): boolean {
	if (!el.isConnected) return false
	const rect = el.getBoundingClientRect()
	if (rect.width === 0 && rect.height === 0) return false
	const style = getComputedStyle(el)
	if (style.display === 'none' || style.visibility === 'hidden') return false
	return true
}

const HASHED_ID = /^[a-zA-Z]*[_-]?[a-f0-9]{6,}$/
const NUMERIC_START = /^[0-9]/

function isStableId(id: string): boolean {
	if (!id) return false
	if (NUMERIC_START.test(id)) return false
	if (HASHED_ID.test(id)) return false
	if (id.length > 64) return false
	return true
}

const HASHED_CLASS = /[_-][a-zA-Z0-9]{5,}$/

function isStableClass(cls: string): boolean {
	if (!cls) return false
	if (NUMERIC_START.test(cls)) return false
	// CSS Modules / styled-components style hashing
	if (HASHED_CLASS.test(cls) && cls.length > 10) return false
	if (cls.length > 40) return false
	return true
}

function cssEscape(value: string): string {
	if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') {
		return CSS.escape(value)
	}
	return value.replace(/([^a-zA-Z0-9_-])/g, '\\$1')
}
