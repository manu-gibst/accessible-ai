// Send one answer and its photo using the linked session described by the WhatsApp skill.
// Both are read from stdin and never passed through command-line arguments.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createRequire } = require('node:module');

async function main() {
  const skillScript = process.argv[2];
  if (!skillScript || !fs.existsSync(skillScript)) throw Error('WhatsApp skill unavailable');
  const skillRequire = createRequire(path.resolve(skillScript));
  const { Client, LocalAuth, MessageMedia } = skillRequire('whatsapp-web.js');
  const payload = await new Promise((resolve, reject) => {
    let input = '';
    process.stdin.setEncoding('utf8');
    process.stdin.on('data', chunk => {
      input += chunk;
      if (input.length > 20_000_000) reject(Error('Delivery payload too large'));
    });
    process.stdin.on('end', () => resolve(JSON.parse(input)));
    process.stdin.on('error', reject);
  });
  const withPhoto = payload.photo !== undefined;
  if (!/^\+[1-9][0-9]{7,14}$/.test(payload.number) || typeof payload.answer !== 'string' ||
      !payload.answer.trim() || (withPhoto && (typeof payload.photo !== 'string' ||
      !payload.photo.startsWith('/9j/') || payload.photo.length > 16_000_000)))
    throw Error('Invalid delivery payload');

  // The hosted app keeps its own session under its data folder; the PC keeps the skill's.
  const dataPath = process.env.ACCESSIBLE_AI_WHATSAPP_AUTH ||
    path.join(os.homedir(), '.config', 'hall17-whatsapp');
  const client = new Client({
    authStrategy: new LocalAuth({ dataPath }),
    puppeteer: { headless: true, args: ['--no-sandbox'] },
  });
  let settled = false;
  const ready = new Promise((resolve, reject) => {
    client.once('ready', resolve);
    client.once('qr', () => reject(Error('WhatsApp account is not linked')));
    client.once('auth_failure', () => reject(Error('WhatsApp authentication failed')));
  });
  try {
    await client.initialize();
    await ready;
    const chat = await client.getChatById(`${payload.number.slice(1)}@c.us`);
    async function confirmed(message) {
      let ack = message.ack;
      for (let i = 0; i < 30 && ack < 1; i++) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        const recent = await chat.fetchMessages({ limit: 5, fromMe: true });
        const found = recent.find(item => item.id._serialized === message.id._serialized);
        if (found) ack = found.ack;
      }
      if (ack < 1) throw Error('Message was not confirmed by WhatsApp');
    }
    if (withPhoto) {
      const media = new MessageMedia('image/jpeg', payload.photo, 'accessible-ai.jpg');
      const shortAnswer = payload.answer.length <= 900;
      await confirmed(await chat.sendMessage(media, { caption: shortAnswer ? payload.answer : 'Accessible AI photo' }));
      if (!shortAnswer) await confirmed(await chat.sendMessage(payload.answer));
    } else {
      // The already-running PC app can outlive a helper update during deployment.
      await confirmed(await chat.sendMessage(payload.answer));
    }
    settled = true;
    process.stdout.write('{"sent":true}');
  } finally {
    await new Promise(resolve => setTimeout(resolve, settled ? 3000 : 0));
    try { await client.destroy(); }
    catch (error) { if (!settled) throw error; }
  }
}

main().catch(() => { process.exitCode = 1; });
