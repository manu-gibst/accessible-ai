import { test } from 'node:test';
import assert from 'node:assert/strict';
import { applyPairingMessage, isAccessRemoved, INITIAL_PAIRING } from '../lib/pairing.ts';

const context = { origin: 'https://example.test', legacyLink: 'https://example.test/phone-camera.html?backend=desktop' };

test('a pairing_link message becomes a full link and ends the pending state', () => {
  const state = applyPairingMessage(
    { link: null, pending: true },
    { type: 'pairing_link', path: '/pair/abc', expires_in: 600 },
    context
  );
  assert.deepEqual(state, { link: 'https://example.test/pair/abc', pending: false });
});

test('a pairing_link path that is not a site path is ignored', () => {
  assert.deepEqual(applyPairingMessage(INITIAL_PAIRING, { type: 'pairing_link', path: '//evil.test/x' }, context), INITIAL_PAIRING);
  assert.deepEqual(applyPairingMessage(INITIAL_PAIRING, { type: 'pairing_link', path: 'evil.test' }, context), INITIAL_PAIRING);
  assert.deepEqual(applyPairingMessage(INITIAL_PAIRING, { type: 'pairing_link' }, context), INITIAL_PAIRING);
});

test('an error while pairing is pending falls back to the legacy link', () => {
  const state = applyPairingMessage(
    { link: null, pending: true },
    { type: 'error', message: 'Pairing needs the hosted server.' },
    context
  );
  assert.deepEqual(state, { link: context.legacyLink, pending: false });
});

test('an unrelated error or message leaves the state alone', () => {
  assert.deepEqual(applyPairingMessage(INITIAL_PAIRING, { type: 'error', message: 'x' }, context), INITIAL_PAIRING);
  assert.deepEqual(applyPairingMessage(INITIAL_PAIRING, { type: 'status' }, context), INITIAL_PAIRING);
});

test('only close code 1008 means access was removed', () => {
  assert.equal(isAccessRemoved({ code: 1008 }), true);
  assert.equal(isAccessRemoved({ code: 1000 }), false);
  assert.equal(isAccessRemoved({ code: 1006 }), false);
});
