/**
 * Safely extract a human-readable error detail from Axios responses,
 * including Blob payloads returned when responseType is 'blob'.
 */
export async function extractApiErrorMessage(err, fallback = 'Failed to generate PDF sheet') {
  const data = err?.response?.data;

  if (typeof Blob !== 'undefined' && data instanceof Blob) {
    try {
      const text = await data.text();
      if (text) {
        try {
          const parsed = JSON.parse(text);
          if (typeof parsed?.detail === 'string' && parsed.detail.trim()) {
            return parsed.detail;
          }
        } catch {
          if (text.trim() && text.trim().length < 200) {
            return text.trim();
          }
        }
      }
    } catch {
      // Ignore Blob read failures and fall back below
    }
  }

  if (typeof data?.detail === 'string' && data.detail.trim()) {
    return data.detail;
  }

  if (!err?.response && err?.message) {
    return `Network error: ${err.message}`;
  }

  return fallback;
}

/**
 * Derive unambiguous Print Studio state across loading, error, empty inventory, and ready states.
 */
export function getPrintStudioState({
  inventoryLoading,
  inventoryError,
  previewLoading,
  previewError,
  unassignedAvailable,
  previewData,
  validationError,
  downloading,
}) {
  const hasPreviewCount = typeof previewData?.unassigned_available === 'number';
  const confirmedAvailable = hasPreviewCount
    ? previewData.unassigned_available
    : inventoryLoading || inventoryError
      ? null
      : unassignedAvailable;

  const isLoading = Boolean(inventoryLoading || previewLoading);
  const apiError = inventoryError || previewError || '';
  const isEmptyInventory = !isLoading && !apiError && confirmedAvailable === 0;
  const canExport =
    !isLoading &&
    !downloading &&
    !apiError &&
    !validationError &&
    typeof confirmedAvailable === 'number' &&
    confirmedAvailable > 0;

  return {
    confirmedAvailable,
    isLoading,
    apiError,
    isEmptyInventory,
    canExport,
  };
}
