// Link the hosted app's WhatsApp account once. Prints a QR code to scan in WhatsApp >
// Settings > Linked devices > Link a device, then exits when the session is saved.
// This file is also the anchor scripts/whatsapp_send.cjs resolves whatsapp-web.js from
// (ACCESSIBLE_AI_WHATSAPP_SKILL), so it must stay in this folder.
const { Client, LocalAuth } = require('whatsapp-web.js');
const qrcode = require('qrcode-terminal');

const dataPath = process.env.ACCESSIBLE_AI_WHATSAPP_AUTH;
if (!dataPath) {
  console.error('Set ACCESSIBLE_AI_WHATSAPP_AUTH to the WhatsApp data folder.');
  process.exit(2);
}
const client = new Client({
  authStrategy: new LocalAuth({ dataPath }),
  puppeteer: { headless: true, args: ['--no-sandbox'] },
});
client.on('qr', qr => {
  console.log('Scan this in WhatsApp > Settings > Linked devices > Link a device:');
  qrcode.generate(qr, { small: true });
});
client.once('ready', async () => {
  console.log('Linked. Saving the session...');
  await new Promise(resolve => setTimeout(resolve, 5000));
  await client.destroy();
  console.log('Done.');
  process.exit(0);
});
client.once('auth_failure', message => {
  console.error('WhatsApp authentication failed:', message);
  process.exit(1);
});
client.initialize();
