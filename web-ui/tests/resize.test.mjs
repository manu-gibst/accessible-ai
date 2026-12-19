import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fitWithin, MAX_PHOTO_SIDE } from '../lib/resize.ts';

test('caps the long side at 2048 and keeps the aspect ratio', () => {
  assert.equal(MAX_PHOTO_SIDE, 2048);
  assert.deepEqual(fitWithin(4000, 3000), { width: 2048, height: 1536 });
  assert.deepEqual(fitWithin(1944, 2592), { width: 1536, height: 2048 });
});

test('never enlarges a smaller photo', () => {
  assert.deepEqual(fitWithin(640, 480), { width: 640, height: 480 });
  assert.deepEqual(fitWithin(2048, 1000), { width: 2048, height: 1000 });
});

test('keeps a very thin image at least one pixel high', () => {
  assert.deepEqual(fitWithin(10000, 2), { width: 2048, height: 1 });
});
