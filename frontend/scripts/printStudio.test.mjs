import test from 'node:test';
import assert from 'node:assert/strict';
import { extractApiErrorMessage, getPrintStudioState } from '../src/utils/printStudioUtils.js';

test('extractApiErrorMessage parses Blob-based JSON detail', async () => {
  const blob = new Blob([JSON.stringify({ detail: 'No unassigned QR codes available to print' })], {
    type: 'application/json',
  });
  const msg = await extractApiErrorMessage({ response: { status: 404, data: blob } });
  assert.equal(msg, 'No unassigned QR codes available to print');
});

test('extractApiErrorMessage handles plain text Blob and invalid/empty Blob safely', async () => {
  const textBlob = new Blob(['Upstream unavailable'], { type: 'text/plain' });
  assert.equal(await extractApiErrorMessage({ response: { data: textBlob } }), 'Upstream unavailable');

  const emptyBlob = new Blob([''], { type: 'application/json' });
  assert.equal(
    await extractApiErrorMessage({ response: { data: emptyBlob } }, 'Fallback message'),
    'Fallback message'
  );
});

test('extractApiErrorMessage handles network errors and standard JSON errors', async () => {
  const netMsg = await extractApiErrorMessage({ message: 'Network Error' });
  assert.equal(netMsg, 'Network error: Network Error');

  const jsonMsg = await extractApiErrorMessage({ response: { data: { detail: 'Bad request' } } });
  assert.equal(jsonMsg, 'Bad request');
});

test('getPrintStudioState distinguishes loading, API error, empty inventory, and ready states', () => {
  const loading = getPrintStudioState({
    inventoryLoading: true,
    inventoryError: '',
    previewLoading: false,
    previewError: '',
    unassignedAvailable: 0,
    previewData: null,
    validationError: '',
    downloading: false,
  });
  assert.equal(loading.isLoading, true);
  assert.equal(loading.isEmptyInventory, false);
  assert.equal(loading.canExport, false);

  const failed = getPrintStudioState({
    inventoryLoading: false,
    inventoryError: 'Network error: Network Error',
    previewLoading: false,
    previewError: '',
    unassignedAvailable: 0,
    previewData: null,
    validationError: '',
    downloading: false,
  });
  assert.equal(failed.apiError, 'Network error: Network Error');
  assert.equal(failed.isEmptyInventory, false);
  assert.equal(failed.canExport, false);

  const empty = getPrintStudioState({
    inventoryLoading: false,
    inventoryError: '',
    previewLoading: false,
    previewError: '',
    unassignedAvailable: 0,
    previewData: { unassigned_available: 0, qrs_per_page: 24, total_pages: 1 },
    validationError: '',
    downloading: false,
  });
  assert.equal(empty.isEmptyInventory, true);
  assert.equal(empty.canExport, false);

  const single = getPrintStudioState({
    inventoryLoading: false,
    inventoryError: '',
    previewLoading: false,
    previewError: '',
    unassignedAvailable: 1,
    previewData: { unassigned_available: 1, qrs_per_page: 24, total_pages: 1 },
    validationError: '',
    downloading: false,
  });
  assert.equal(single.isEmptyInventory, false);
  assert.equal(single.canExport, true);

  const inFlight = getPrintStudioState({
    inventoryLoading: false,
    inventoryError: '',
    previewLoading: false,
    previewError: '',
    unassignedAvailable: 10,
    previewData: { unassigned_available: 10, qrs_per_page: 24, total_pages: 1 },
    validationError: '',
    downloading: true,
  });
  assert.equal(inFlight.canExport, false);
});
