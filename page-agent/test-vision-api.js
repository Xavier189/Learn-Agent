const API_KEY = 'tp-c47vd3efit03him114tn1kph8h90vaav86aj825hjk1ha9pt'
const BASE_URL = 'https://token-plan-cn.xiaomimimo.com/v1'
const MODEL = 'mimo-v2.5'

// Test 1: Try Anthropic format
async function testAnthropicFormat() {
	console.log('Test 1: Anthropic format (POST /v1/messages)')
	try {
		const response = await fetch(`${BASE_URL}/messages`, {
			method: 'POST',
			headers: {
				'Content-Type': 'application/json',
				'x-api-key': API_KEY,
				'anthropic-version': '2023-06-01',
			},
			body: JSON.stringify({
				model: MODEL,
				max_tokens: 100,
				messages: [{ role: 'user', content: 'Say hello' }],
			}),
		})
		console.log('Status:', response.status)
		const data = await response.text()
		console.log('Response:', data.substring(0, 200))
	} catch (e) {
		console.log('Error:', e.message)
	}
}

// Test 2: Try OpenAI format
async function testOpenAIFormat() {
	console.log('\nTest 2: OpenAI format (POST /v1/chat/completions)')
	try {
		const response = await fetch(`${BASE_URL}/chat/completions`, {
			method: 'POST',
			headers: {
				'Content-Type': 'application/json',
				Authorization: `Bearer ${API_KEY}`,
			},
			body: JSON.stringify({
				model: MODEL,
				max_tokens: 100,
				messages: [{ role: 'user', content: 'Say hello' }],
			}),
		})
		console.log('Status:', response.status)
		const data = await response.text()
		console.log('Response:', data.substring(0, 200))
	} catch (e) {
		console.log('Error:', e.message)
	}
}

// Test 3: Try with image (vision)
async function testVisionFormat() {
	console.log('\nTest 3: Vision with OpenAI format')
	// 1x1 red pixel PNG
	const testImage =
		'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg=='
	try {
		const response = await fetch(`${BASE_URL}/chat/completions`, {
			method: 'POST',
			headers: {
				'Content-Type': 'application/json',
				Authorization: `Bearer ${API_KEY}`,
			},
			body: JSON.stringify({
				model: MODEL,
				max_tokens: 100,
				messages: [
					{
						role: 'user',
						content: [
							{ type: 'text', text: 'What color is this image? Reply with one word.' },
							{ type: 'image_url', image_url: { url: `data:image/png;base64,${testImage}` } },
						],
					},
				],
			}),
		})
		console.log('Status:', response.status)
		const data = await response.text()
		console.log('Response:', data.substring(0, 200))
	} catch (e) {
		console.log('Error:', e.message)
	}
}

async function main() {
	await testAnthropicFormat()
	await testOpenAIFormat()
	await testVisionFormat()
}

main()
