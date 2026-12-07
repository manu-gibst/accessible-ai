import { DurableObject } from 'cloudflare:workers';
import { answerImage, bytesBase64, imageBytes } from './cloud-ai.mjs';

const MAX_PHOTOS = 8;
const MAX_PHOTO_BYTES = 40 * 1024 * 1024;

export class CloudFallback extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    // Session memory only. No Durable Object storage, R2, or request logging.
    this.clients = new Map();
    this.photos = new Map();
    this.busy = false;
    this.status = {
      type: 'status', backend: 'cloud', phase: 'idle', message: 'Cloud camera is ready.',
      response: '', formatted_response: '', position: 0, total: 0, request_id: 0,
    };
  }

  async fetch(request) {
    if (request.headers.get('Upgrade')?.toLowerCase() !== 'websocket')
      return new Response('WebSocket upgrade required.', { status: 426 });
    const role = new URL(request.url).searchParams.get('preview') === '1' ? 'viewer' : 'camera';
    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);
    server.accept(); // Keep this session in memory while sockets remain open.
    this.clients.set(server, { role, source: 'wearable', subscribed: false });
    server.addEventListener('message', event => { void this.webSocketMessage(server, event.data); });
    server.addEventListener('close', () => this.disconnect(server));
    server.addEventListener('error', () => this.disconnect(server));
    this.send(server, this.status);
    if (role === 'viewer') this.send(server, { type: 'camera_state', staged: false });
    else this.send(server, { type: 'stream_control', enabled: this.hasViewer('wearable') });
    return new Response(null, { status: 101, webSocket: client });
  }

  sockets(role) {
    return [...this.clients].filter(([, state]) => state.role === role).map(([ws]) => ws);
  }

  send(ws, message) {
    try { ws.send(JSON.stringify(message)); } catch { /* Socket closed. */ }
  }

  broadcast(message, role = 'viewer') {
    for (const ws of this.sockets(role)) this.send(ws, message);
  }

  hasViewer(source) {
    return this.sockets('viewer').some(ws => {
      const state = this.clients.get(ws);
      return state.subscribed && state.source === source;
    });
  }

  phoneConnected() {
    return this.sockets('camera').some(ws => this.clients.get(ws).source === 'phone');
  }

  broadcastPresence() {
    this.broadcast({ type: 'camera_presence', phone_connected: this.phoneConnected() });
  }

  updateStreamControl() {
    for (const ws of this.sockets('camera')) {
      const source = this.clients.get(ws).source;
      this.send(ws, { type: 'stream_control', enabled: this.hasViewer(source) });
    }
  }

  listPhotos() {
    return [...this.photos.values()].reverse().map(({ bytes, ...photo }) => photo);
  }

  broadcastGallery() {
    this.broadcast({ type: 'gallery_list', photos: this.listPhotos() });
  }

  photo(id) {
    if (typeof id !== 'string' || !this.photos.has(id)) throw new Error('Photo not found.');
    return this.photos.get(id);
  }

  savePhoto(ws, message) {
    const bytes = imageBytes(message.data);
    const total = [...this.photos.values()].reduce((size, photo) => size + photo.bytes.length, 0);
    if (this.photos.size >= MAX_PHOTOS || total + bytes.length > MAX_PHOTO_BYTES)
      throw new Error('Cloud session is full. Remove a photo before capturing another.');
    const thumbnail = typeof message.thumbnail === 'string' && message.thumbnail.length <= 140000
      ? message.thumbnail : '';
    const id = crypto.randomUUID();
    this.photos.set(id, {
      id, created_at: new Date().toISOString(), state: 'Pending', ai_status: null,
      answer: '', error: '', thumbnail, bytes,
    });
    this.send(ws, { type: 'gallery_captured', id });
    this.broadcastGallery();
  }

  async likePhoto(id, prompt) {
    if (this.busy) throw new Error('Wait for the current AI request to finish.');
    const photo = this.photo(id);
    if (photo.state !== 'Pending') throw new Error('Only pending photos can be sent to AI.');
    this.busy = true;
    photo.state = 'Processing'; photo.ai_status = 'processing'; photo.error = '';
    this.broadcastGallery();
    try {
      photo.answer = await answerImage(this.env, bytesBase64(photo.bytes), prompt);
      photo.ai_status = 'done';
    } catch (error) {
      photo.state = 'Pending'; photo.ai_status = null;
      photo.error = error.message.startsWith('Cloud AI') ? error.message : 'Could not process photo. Try again.';
    } finally {
      this.busy = false;
      this.broadcastGallery();
    }
  }

  async answerDirect(encoded, prompt) {
    if (this.busy) throw new Error('Wait for the current AI request to finish.');
    this.busy = true;
    this.status = { ...this.status, phase: 'generating', message: 'Cloud AI is reading your image...',
      response: '', formatted_response: '', position: 0, total: 0, request_id: this.status.request_id + 1 };
    this.broadcast(this.status);
    try {
      const answer = await answerImage(this.env, encoded, prompt);
      this.status = { ...this.status, phase: 'ready', message: 'Cloud answer ready. Desktop typing needs the PC.',
        response: answer, formatted_response: answer, total: answer.length };
    } catch (error) {
      this.status = { ...this.status, phase: 'error', message: error.message.startsWith('Cloud AI')
        ? error.message : 'Could not process image. Try again.' };
    } finally {
      this.busy = false;
      this.broadcast(this.status);
    }
  }

  async webSocketMessage(ws, raw) {
    try {
      if (typeof raw !== 'string') throw new Error('Expected a JSON message.');
      const message = JSON.parse(raw);
      if (!message || typeof message !== 'object' || Array.isArray(message))
        throw new Error('Expected a JSON message.');
      const state = this.clients.get(ws);
      if (!state) return;
      const viewer = state.role === 'viewer';
      switch (message.type) {
        case 'camera_register':
          if (viewer || message.source !== 'phone') throw new Error('Invalid camera registration.');
          state.source = 'phone';
          this.send(ws, { type: 'stream_control', enabled: this.hasViewer('phone') });
          this.broadcastPresence();
          break;
        case 'camera_presence_request':
          this.send(ws, { type: 'camera_presence', phone_connected: this.phoneConnected() });
          break;
        case 'stream_subscribe':
          if (!viewer || !['wearable', 'phone'].includes(message.source)) throw new Error('Invalid stream subscription.');
          state.source = message.source; state.subscribed = message.enabled === true;
          this.updateStreamControl();
          break;
        case 'stream_frame':
          if (viewer || typeof message.data !== 'string' || message.data.length > 140000)
            throw new Error('Invalid camera stream frame.');
          imageBytes(message.data);
          for (const client of this.sockets('viewer')) {
            const target = this.clients.get(client);
            if (target.subscribed && target.source === state.source)
              this.send(client, { type: 'stream_frame', data: message.data });
          }
          break;
        case 'capture_request': {
          if (!viewer || message.source !== 'phone') throw new Error('Invalid capture request.');
          const phone = this.sockets('camera').find(client => this.clients.get(client).source === 'phone');
          if (!phone) throw new Error('Phone camera is not connected.');
          this.send(phone, { type: 'capture_request' });
          break;
        }
        case 'capture_photo':
          if (viewer) throw new Error('Only a camera can capture a gallery photo.');
          this.savePhoto(ws, message);
          break;
        case 'gallery_list':
          this.send(ws, { type: 'gallery_list', photos: this.listPhotos() });
          break;
        case 'gallery_get':
          this.send(ws, { type: 'gallery_photo', id: message.id, data: bytesBase64(this.photo(message.id).bytes) });
          break;
        case 'gallery_remove':
          this.photo(message.id);
          this.photos.delete(message.id);
          this.broadcastGallery();
          break;
        case 'gallery_finish': {
          const photo = this.photo(message.id);
          if (photo.ai_status !== 'done') throw new Error('Read the answer before finishing this photo.');
          photo.state = 'Finished'; this.broadcastGallery();
          break;
        }
        case 'gallery_like':
          if (!viewer) throw new Error('Photo gallery unavailable.');
          await this.likePhoto(message.id, message.prompt || '');
          break;
        case 'image':
          if (viewer) await this.answerDirect(message.data, message.prompt || '');
          else this.savePhoto(ws, message);
          break;
        case 'knowledge_status':
          this.send(ws, { type: 'knowledge_status', documents: [], excerpts: 0 });
          break;
        case 'whatsapp_config':
          this.send(ws, { type: 'whatsapp_config', available: false, numbers: [] });
          break;
        default:
          throw new Error('This feature needs the PC connection.');
      }
    } catch (error) {
      const publicErrors = /^(Photo not found|Only pending photos|Read the answer|Wait for the current|Instructions must|Invalid |Expected a JSON|Only a camera|Phone camera is not connected|Photo gallery unavailable|This feature needs|Cloud session|Cloud AI|Image |Use a JPEG)/;
      const safe = error instanceof SyntaxError ? 'Expected a JSON message.'
        : publicErrors.test(error.message) ? error.message : 'Request failed. Try again.';
      this.send(ws, { type: 'error', message: safe });
    }
  }

  disconnect(ws) {
    const state = this.clients.get(ws);
    this.clients.delete(ws);
    if (state?.role === 'camera' && state.source === 'phone') this.broadcastPresence();
    if (state?.role === 'viewer') this.updateStreamControl();
    if (this.clients.size === 0) {
      this.photos.clear();
      this.status.response = '';
      this.status.formatted_response = '';
    }
  }
}
