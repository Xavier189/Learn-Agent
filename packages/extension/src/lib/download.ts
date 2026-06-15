/**
 * Trigger a browser download of an in-memory binary blob.
 *
 * Used by the LLM-authored Compose flow when the user accepts a draft skill,
 * keeping the blob-URL bookkeeping in one place.
 */
export function triggerBrowserDownload(
	bytes: Uint8Array,
	fileName: string,
	mimeType = 'application/zip'
): void {
	// Copy into a fresh ArrayBuffer to satisfy Blob's BlobPart typing across
	// TS lib variants — fflate returns a Uint8Array view that some lib.dom
	// versions reject.
	const blob = new Blob([new Uint8Array(bytes)], { type: mimeType })
	const url = URL.createObjectURL(blob)
	const a = document.createElement('a')
	a.href = url
	a.download = fileName
	a.click()
	URL.revokeObjectURL(url)
}
