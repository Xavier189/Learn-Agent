// Run this in browser console on a page where PageAgent has markers
// It will list all elements injected by PageAgent

console.log('=== PageAgent Injected Elements ===')

// 1. Highlight container
const container = document.getElementById('playwright-highlight-container')
console.log('\n1. Highlight container:', container ? 'FOUND' : 'NOT FOUND')
if (container) {
	console.log('   Children count:', container.children.length)
	console.log('   display:', getComputedStyle(container).display)
}

// 2. SimulatorMask
const maskElements = document.querySelectorAll('[data-page-agent-ignore]')
console.log('\n2. data-page-agent-ignore elements:', maskElements.length)
maskElements.forEach((el, i) => {
	console.log(`   [${i}] tag=${el.tagName}, id=${el.id}, class=${el.className}`)
})

// 3. data-page-agent-not-interactive
const notInteractive = document.querySelectorAll('[data-page-agent-not-interactive]')
console.log('\n3. data-page-agent-not-interactive elements:', notInteractive.length)

// 4. All fixed position elements with high z-index
const fixedHighZ = []
document.querySelectorAll('*').forEach((el) => {
	const style = getComputedStyle(el)
	if (style.position === 'fixed' && parseInt(style.zIndex) > 1000) {
		fixedHighZ.push({
			tag: el.tagName,
			id: el.id,
			class: el.className,
			zIndex: style.zIndex,
			pointerEvents: style.pointerEvents,
		})
	}
})
console.log('\n4. Fixed position with z-index > 1000:', fixedHighZ.length)
fixedHighZ.forEach((el, i) => {
	console.log(`   [${i}]`, el)
})

// 5. playwright-highlight-label
const labels = document.querySelectorAll('.playwright-highlight-label')
console.log('\n5. playwright-highlight-label:', labels.length)
