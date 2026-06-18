import { Motion } from 'ai-motion'

import { isPageDark } from './checkDarkMode'

import styles from './SimulatorMask.module.css'
import cursorStyles from './cursor.module.css'

const SVG_NS = 'http://www.w3.org/2000/svg'
const MAX_TRAJECTORY_POINTS = 30

type TrajectoryKind = 'click' | 'input' | 'select'

interface TrajectoryNode {
	x: number
	y: number
	kind: TrajectoryKind
	circle: SVGCircleElement
	label?: SVGTextElement
	connector?: SVGPathElement
}

export class SimulatorMask extends EventTarget {
	shown: boolean = false
	wrapper = document.createElement('div')
	motion: Motion | null = null

	#disposed = false

	#cursor = document.createElement('div')

	#currentCursorX = 0
	#currentCursorY = 0

	#targetCursorX = 0
	#targetCursorY = 0

	#trajectoryLayer: SVGSVGElement
	#trajectoryNodes: TrajectoryNode[] = []

	constructor() {
		super()

		this.wrapper.id = 'page-agent-runtime_simulator-mask'
		this.wrapper.className = styles.wrapper
		// Default to executor accent — `setMode` flips this on demand.
		this.wrapper.setAttribute('data-mode', 'agent')
		this.wrapper.setAttribute('data-browser-use-ignore', 'true')
		this.wrapper.setAttribute('data-page-agent-ignore', 'true')

		try {
			const motion = new Motion({
				mode: isPageDark() ? 'dark' : 'light',
				styles: { position: 'absolute', inset: '0' },
			})
			this.motion = motion
			this.wrapper.appendChild(motion.element)
			motion.autoResize(this.wrapper)
		} catch (e) {
			console.warn('[SimulatorMask] Motion overlay unavailable:', e)
		}

		// Capture all mouse, keyboard, and wheel events
		this.wrapper.addEventListener('click', (e) => {
			e.stopPropagation()
			e.preventDefault()
		})
		this.wrapper.addEventListener('mousedown', (e) => {
			e.stopPropagation()
			e.preventDefault()
		})
		this.wrapper.addEventListener('mouseup', (e) => {
			e.stopPropagation()
			e.preventDefault()
		})
		this.wrapper.addEventListener('mousemove', (e) => {
			e.stopPropagation()
			e.preventDefault()
		})
		this.wrapper.addEventListener('wheel', (e) => {
			e.stopPropagation()
			e.preventDefault()
		})
		this.wrapper.addEventListener('keydown', (e) => {
			e.stopPropagation()
			e.preventDefault()
		})
		this.wrapper.addEventListener('keyup', (e) => {
			e.stopPropagation()
			e.preventDefault()
		})

		// Trajectory layer — sits between motion overlay and cursor so that
		// nodes glow on top of the dimmed background but underneath the AI
		// pointer.
		this.#trajectoryLayer = document.createElementNS(SVG_NS, 'svg')
		this.#trajectoryLayer.setAttribute('class', styles.trajectoryLayer)
		this.#trajectoryLayer.setAttribute('aria-hidden', 'true')
		this.wrapper.appendChild(this.#trajectoryLayer)

		// Create AI cursor
		this.#createCursor()
		// this.show()

		document.body.appendChild(this.wrapper)

		this.#moveCursorToTarget()

		// global events
		// @note Mask should be isolated from the rest of the code.
		// Global events are easier to manage and cleanup.

		const movePointerToListener = (event: Event) => {
			const { x, y } = (event as CustomEvent).detail
			this.setCursorPosition(x, y)
		}
		const clickPointerListener = () => {
			this.triggerClickAnimation()
		}
		const enablePassThroughListener = () => {
			this.wrapper.style.pointerEvents = 'none'
		}
		const disablePassThroughListener = () => {
			this.wrapper.style.pointerEvents = 'auto'
		}
		const trajectoryPointListener = (event: Event) => {
			const { x, y, label, kind } = (event as CustomEvent).detail as {
				x: number
				y: number
				label?: string
				kind?: TrajectoryKind
			}
			this.addTrajectoryPoint(x, y, label, kind ?? 'click')
		}
		const trajectoryClearListener = () => {
			this.clearTrajectory()
		}
		const macroBoundaryListener = (event: Event) => {
			const { phase } = (event as CustomEvent).detail as {
				name: string
				phase: 'begin' | 'end'
			}
			this.flashMacroRibbon(phase)
		}
		const modeListener = (event: Event) => {
			const { mode } = (event as CustomEvent).detail as { mode: 'agent' | 'explorer' }
			this.setMode(mode)
		}

		window.addEventListener('PageAgent::MovePointerTo', movePointerToListener)
		window.addEventListener('PageAgent::ClickPointer', clickPointerListener)
		window.addEventListener('PageAgent::EnablePassThrough', enablePassThroughListener)
		window.addEventListener('PageAgent::DisablePassThrough', disablePassThroughListener)
		window.addEventListener('PageAgent::TrajectoryPoint', trajectoryPointListener)
		window.addEventListener('PageAgent::TrajectoryClear', trajectoryClearListener)
		window.addEventListener('PageAgent::MacroBoundary', macroBoundaryListener)
		window.addEventListener('PageAgent::Mode', modeListener)

		this.addEventListener('dispose', () => {
			window.removeEventListener('PageAgent::MovePointerTo', movePointerToListener)
			window.removeEventListener('PageAgent::ClickPointer', clickPointerListener)
			window.removeEventListener('PageAgent::EnablePassThrough', enablePassThroughListener)
			window.removeEventListener('PageAgent::DisablePassThrough', disablePassThroughListener)
			window.removeEventListener('PageAgent::TrajectoryPoint', trajectoryPointListener)
			window.removeEventListener('PageAgent::TrajectoryClear', trajectoryClearListener)
			window.removeEventListener('PageAgent::MacroBoundary', macroBoundaryListener)
			window.removeEventListener('PageAgent::Mode', modeListener)
		})
	}

	#createCursor() {
		this.#cursor.className = cursorStyles.cursor

		// Create ripple effect container
		const rippleContainer = document.createElement('div')
		rippleContainer.className = cursorStyles.cursorRipple
		this.#cursor.appendChild(rippleContainer)

		// Create filling layer
		const fillingLayer = document.createElement('div')
		fillingLayer.className = cursorStyles.cursorFilling
		this.#cursor.appendChild(fillingLayer)

		// Create border layer
		const borderLayer = document.createElement('div')
		borderLayer.className = cursorStyles.cursorBorder
		this.#cursor.appendChild(borderLayer)

		this.wrapper.appendChild(this.#cursor)
	}

	#moveCursorToTarget() {
		if (this.#disposed) return

		const newX = this.#currentCursorX + (this.#targetCursorX - this.#currentCursorX) * 0.2
		const newY = this.#currentCursorY + (this.#targetCursorY - this.#currentCursorY) * 0.2

		const xDistance = Math.abs(newX - this.#targetCursorX)
		if (xDistance > 0) {
			if (xDistance < 2) {
				this.#currentCursorX = this.#targetCursorX
			} else {
				this.#currentCursorX = newX
			}
			this.#cursor.style.left = `${this.#currentCursorX}px`
		}

		const yDistance = Math.abs(newY - this.#targetCursorY)
		if (yDistance > 0) {
			if (yDistance < 2) {
				this.#currentCursorY = this.#targetCursorY
			} else {
				this.#currentCursorY = newY
			}
			this.#cursor.style.top = `${this.#currentCursorY}px`
		}

		requestAnimationFrame(() => this.#moveCursorToTarget())
	}

	setCursorPosition(x: number, y: number) {
		if (this.#disposed) return

		this.#targetCursorX = x
		this.#targetCursorY = y
	}

	triggerClickAnimation() {
		if (this.#disposed) return

		this.#cursor.classList.remove(cursorStyles.clicking)
		// Force reflow to restart animation
		void this.#cursor.offsetHeight
		this.#cursor.classList.add(cursorStyles.clicking)
	}

	/**
	 * Drop a trajectory beacon at the given viewport coordinates. Each beacon
	 * pulses in, optionally renders a short text label, and is connected to
	 * the previous beacon by a flowing dashed line. Past the cap defined by
	 * `MAX_TRAJECTORY_POINTS`, the oldest node is faded out and removed so
	 * the layer stays readable on long sessions.
	 */
	addTrajectoryPoint(x: number, y: number, label?: string, kind: TrajectoryKind = 'click') {
		if (this.#disposed) return
		// Auto-show the mask the first time we receive activity. Trajectory
		// arrives during execution, the mask should already be visible — but
		// guard against the bare case (e.g. unit harness) so nodes are not
		// invisible.
		if (!this.shown) {
			this.show()
		}

		const previous = this.#trajectoryNodes[this.#trajectoryNodes.length - 1]

		const circle = document.createElementNS(SVG_NS, 'circle') as SVGCircleElement
		circle.setAttribute('class', styles.trajectoryNode)
		circle.setAttribute('cx', `${x}`)
		circle.setAttribute('cy', `${y}`)
		circle.setAttribute('r', '3')
		circle.setAttribute('fill', 'var(--mask-accent)')
		this.#trajectoryLayer.appendChild(circle)

		let connector: SVGPathElement | undefined
		if (previous) {
			connector = document.createElementNS(SVG_NS, 'path') as SVGPathElement
			connector.setAttribute('class', styles.trajectoryLine)
			connector.setAttribute('d', this.#buildConnectorPath(previous, { x, y }))
			this.#trajectoryLayer.insertBefore(connector, circle)
		}

		let labelEl: SVGTextElement | undefined
		if (label) {
			labelEl = document.createElementNS(SVG_NS, 'text') as SVGTextElement
			labelEl.setAttribute('class', styles.trajectoryLabel)
			labelEl.setAttribute('x', `${x + 14}`)
			labelEl.setAttribute('y', `${y - 14}`)
			labelEl.textContent = truncateLabel(label)
			this.#trajectoryLayer.appendChild(labelEl)
		}

		const node: TrajectoryNode = { x, y, kind, circle, connector, label: labelEl }
		this.#trajectoryNodes.push(node)

		while (this.#trajectoryNodes.length > MAX_TRAJECTORY_POINTS) {
			const oldest = this.#trajectoryNodes.shift()
			if (oldest) this.#fadeOutNode(oldest)
		}
	}

	clearTrajectory() {
		if (this.#disposed) return
		const nodes = this.#trajectoryNodes.splice(0, this.#trajectoryNodes.length)
		for (const node of nodes) this.#fadeOutNode(node)
	}

	flashMacroRibbon(phase: 'begin' | 'end') {
		if (this.#disposed) return
		const ribbon = document.createElement('div')
		ribbon.className = styles.macroRibbon
		ribbon.setAttribute('data-phase', phase)
		this.wrapper.appendChild(ribbon)
		// Tear down once the keyframes settle so the DOM does not accumulate
		// invisible overlays. `animationend` fires once because the ribbon has
		// a single named animation.
		const cleanup = () => {
			ribbon.remove()
		}
		ribbon.addEventListener('animationend', cleanup, { once: true })
		// Failsafe — if the animation is interrupted (e.g. dispose during
		// transition), force-remove after a generous timeout.
		setTimeout(cleanup, 1500)
	}

	setMode(mode: 'agent' | 'explorer') {
		this.wrapper.setAttribute('data-mode', mode)
	}

	#buildConnectorPath(from: { x: number; y: number }, to: { x: number; y: number }): string {
		const mode = this.wrapper.getAttribute('data-mode')
		if (mode === 'explorer') {
			// Quadratic curve with a midpoint nudged perpendicular to the
			// segment — gives the explorer trajectory a more "wandering"
			// feel that matches the warm accent.
			const mx = (from.x + to.x) / 2
			const my = (from.y + to.y) / 2
			const dx = to.x - from.x
			const dy = to.y - from.y
			const length = Math.hypot(dx, dy) || 1
			const offset = Math.min(40, length / 4)
			const nx = -dy / length
			const ny = dx / length
			const cx = mx + nx * offset
			const cy = my + ny * offset
			return `M ${from.x} ${from.y} Q ${cx} ${cy} ${to.x} ${to.y}`
		}
		return `M ${from.x} ${from.y} L ${to.x} ${to.y}`
	}

	#fadeOutNode(node: TrajectoryNode) {
		const { circle, connector, label } = node
		const removeAfterFade = (el: SVGElement | undefined) => {
			if (!el) return
			el.classList.add(styles.trajectoryFade)
			el.addEventListener('animationend', () => el.remove(), { once: true })
			// Failsafe in case the element is detached before the animation
			// completes — we'd otherwise leak a hidden but live SVG node.
			setTimeout(() => {
				if (el.isConnected) el.remove()
			}, 1200)
		}
		removeAfterFade(circle)
		removeAfterFade(connector)
		removeAfterFade(label)
	}

	show() {
		if (this.shown || this.#disposed) return

		this.shown = true
		this.motion?.start()
		this.motion?.fadeIn()

		this.wrapper.classList.add(styles.visible)

		// Initialize cursor position
		this.#currentCursorX = window.innerWidth / 2
		this.#currentCursorY = window.innerHeight / 2
		this.#targetCursorX = this.#currentCursorX
		this.#targetCursorY = this.#currentCursorY
		this.#cursor.style.left = `${this.#currentCursorX}px`
		this.#cursor.style.top = `${this.#currentCursorY}px`
	}

	hide() {
		if (!this.shown || this.#disposed) return

		this.shown = false
		this.motion?.fadeOut()
		this.motion?.pause()

		this.#cursor.classList.remove(cursorStyles.clicking)

		setTimeout(() => {
			this.wrapper.classList.remove(styles.visible)
		}, 800) // Match the animation duration
	}

	dispose() {
		this.#disposed = true
		console.log('dispose SimulatorMask')
		this.motion?.dispose()
		this.wrapper.remove()
		this.dispatchEvent(new Event('dispose'))
	}
}

function truncateLabel(label: string): string {
	const trimmed = label.trim().replace(/\s+/g, ' ')
	return trimmed.length > 28 ? trimmed.slice(0, 27) + '…' : trimmed
}
