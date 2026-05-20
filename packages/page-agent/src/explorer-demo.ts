/**
 * IIFE entry for Explorer mode.
 *
 * Usage: inject this script into any page via bookmarklet or <script> tag.
 * It creates a PageAgent in exploration mode — every click/input/select is
 * recorded with stable locators, and meta-tools (begin_macro, end_macro,
 * annotate_atom, snapshot_state) are available to the LLM.
 *
 * When done, call `window.explorer.downloadManifest()` from the console,
 * or tell the agent "导出 manifest" and it will call `done`.
 */
import { Explorer, type ExplorerOptions } from '@page-agent/explorer'
import { PageController } from '@page-agent/page-controller'

// Clean up existing instances
if ((window as any).explorer) {
	;(window as any).explorer.agent.dispose?.()
}

console.log('🔍 page-agent explorer loading...')

const DEMO_MODEL = 'qwen3.5-plus'
const DEMO_BASE_URL = 'https://page-ag-testing-ohftxirgbn.cn-shanghai.fcapp.run'
const DEMO_API_KEY = 'NA'

setTimeout(() => {
	const model = import.meta.env.LLM_MODEL_NAME || DEMO_MODEL
	const baseURL = import.meta.env.LLM_BASE_URL || DEMO_BASE_URL
	const apiKey = import.meta.env.LLM_API_KEY || DEMO_API_KEY

	const pageController = new PageController({ enableMask: true })

	const explorer = new Explorer({
		site: window.location.hostname + window.location.pathname,
		siteDescription: document.title,
		pageController,
		model,
		baseURL,
		apiKey,
		language: 'zh-CN',
		experimentalScriptExecutionTool: true,
	} satisfies ExplorerOptions)

	// Mount to window for console access
	;(window as any).explorer = explorer
	;(window as any).Explorer = Explorer

	console.log('🔍 Explorer ready!')
	console.log('   使用方式:')
	console.log('   1. 在 Panel 里输入指令，如: "录制 dial_customer macro"')
	console.log('   2. 完成后在控制台执行: explorer.downloadManifest()')
	console.log('   3. 或者让 agent 调用 done 工具结束')

	// Auto-start with a prompt asking the user what to explore
	explorer.agent.execute(
		'你好！我已进入探索模式。请告诉我你想录制哪个业务操作（macro），我会边执行边记录。'
	)
})
