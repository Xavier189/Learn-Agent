import type { LLMConfig } from '@page-agent/llms'

// Demo LLM for testing - reads from .env if available
// export const DEMO_MODEL = import.meta.env.LLM_MODEL_NAME || 'qwen3.5-plus'
// export const DEMO_BASE_URL = import.meta.env.LLM_BASE_URL || 'https://page-ag-testing-ohftxirgbn.cn-shanghai.fcapp.run'
// export const DEMO_API_KEY = import.meta.env.LLM_API_KEY || ''

export const DEMO_MODEL = 'deepseek-v4-pro-260425'
export const DEMO_BASE_URL = 'https://ark.cn-beijing.volces.com/api/v3'
export const DEMO_API_KEY = 'ark-63fb4511-8450-40e4-b169-0724c19e6e08-8c573'

export const DEMO_CONFIG: LLMConfig = {
	baseURL: DEMO_BASE_URL,
	model: DEMO_MODEL,
	apiKey: DEMO_API_KEY,
}

// Business system credentials from .env
export const SITE_CONFIGS = {
	jdYxka: {
		name: '京东外呼系统',
		url: import.meta.env.JD_YXKA_url || '',
		username: import.meta.env.JD_YXKA_USERNAME || '',
		password: import.meta.env.JD_YXKA_PASSWORD || '',
	},
	clourge: {
		name: 'Clourge系统',
		url: import.meta.env.clourge_url || '',
		username: import.meta.env.CLOURGE_USERNAME || '',
		password: import.meta.env.CLOURGE_PASSWORD || '',
	},
}

/** Legacy testing endpoints that should be auto-migrated to DEMO_BASE_URL */
export const LEGACY_TESTING_ENDPOINTS = [
	'https://hwcxiuzfylggtcktqgij.supabase.co/functions/v1/llm-testing-proxy',
]

export function isTestingEndpoint(url: string): boolean {
	const normalized = url.replace(/\/+$/, '')
	return normalized === DEMO_BASE_URL || LEGACY_TESTING_ENDPOINTS.some((ep) => normalized === ep)
}

export function migrateLegacyEndpoint(config: LLMConfig): LLMConfig {
	const normalized = config.baseURL.replace(/\/+$/, '')
	if (LEGACY_TESTING_ENDPOINTS.some((ep) => normalized === ep)) {
		return { ...DEMO_CONFIG }
	}
	return config
}
