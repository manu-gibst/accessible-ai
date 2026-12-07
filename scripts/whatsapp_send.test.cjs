const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

function fakeDelivery(answer, expectedCaption, expectedKinds, withPhoto = true) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'accessible-ai-wa-test-'));
  assert.ok(path.resolve(root).startsWith(path.resolve(os.tmpdir()) + path.sep));
  try {
    const moduleDir = path.join(root, 'node_modules', 'whatsapp-web.js');
    const marker = path.join(root, 'calls.json');
    fs.mkdirSync(moduleDir, { recursive: true });
    fs.writeFileSync(path.join(root, 'wa.js'), '');
    fs.writeFileSync(path.join(moduleDir, 'index.js'), `
      const fs = require('node:fs');
      const { EventEmitter } = require('node:events');
      const calls = [];
      class MessageMedia {
        constructor(mimetype, data, filename) { this.mimetype=mimetype; this.data=data; this.filename=filename; }
      }
      class Client extends EventEmitter {
        async initialize() { queueMicrotask(() => this.emit('ready')); }
        async getChatById() { return {
          sendMessage: async (item, options) => {
            if (item instanceof MessageMedia) {
              if (item.mimetype !== 'image/jpeg' || item.data !== '/9j/AA==' ||
                  options.caption !== ${JSON.stringify(expectedCaption)}) throw Error('wrong photo or caption');
              calls.push('media');
            } else {
              if (item !== ${JSON.stringify(answer)}) throw Error('wrong answer text');
              calls.push('text');
            }
            fs.writeFileSync(${JSON.stringify(marker)}, JSON.stringify(calls));
            return { ack: 1 };
          },
          fetchMessages: async () => []
        }; }
        async destroy() { throw Error('browser cleanup failed'); }
      }
      class LocalAuth {}
      module.exports = { Client, LocalAuth, MessageMedia };
    `);
    const result = spawnSync(process.execPath, [path.join(__dirname, 'whatsapp_send.cjs'), path.join(root, 'wa.js')], {
      input: JSON.stringify({ number: '+12345678901', answer, ...(withPhoto ? { photo: '/9j/AA==' } : {}) }),
      encoding: 'utf8', timeout: 10000,
    });
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout, '{"sent":true}');
    assert.deepEqual(JSON.parse(fs.readFileSync(marker, 'utf8')), expectedKinds);
    assert.doesNotMatch(result.stdout + result.stderr, /Private test answer/);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
}

test('short answer is the photo caption and confirmed cleanup failure stays successful', () => {
  fakeDelivery('Private test answer', 'Private test answer', ['media']);
});

test('long answer sends photo then complete text', () => {
  fakeDelivery('x'.repeat(901), 'Accessible AI photo', ['media', 'text']);
});

test('running text-only app can still send after helper updates', () => {
  fakeDelivery('Private test answer', null, ['text'], false);
});
