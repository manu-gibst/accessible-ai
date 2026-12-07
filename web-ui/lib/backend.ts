'use client';

/**
 * Connection to the Accessible AI Python app (accessible_ai/server.py), over the same
 * /ws WebSocket protocol the legacy page (classic.html) uses. Nothing here is a placeholder.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

export type PhotoState = 'Pending' | 'Processing' | 'Finished';

export interface GalleryPhoto {
  id: string;
  created_at: string;
  state: PhotoState;
  ai_status: 'processing' | 'done' | null;
  answer: string;
  error: string;
  /** Base64 JPEG, 360px. */
  thumbnail: string;
  /** On the photo that owns a multi-photo chat: ids of every photo in it, owner first. */
  group?: string[];
  /** On the other photos of a multi-photo chat: the owner's id. They are shown inside that chat. */
  group_of?: string;
}

export interface ServerStatus {
  phase: 'idle' | 'generating' | 'ready' | 'typing' | 'done' | 'error';
  message: string;
  position: number;
  total: number;
}

export interface KnowledgeStatus {
  loaded: boolean;
  documents: string[];
  excerpts: number;
}

export interface WhatsAppState {
  /** Needs the hosted PC connection (token) and a linked WhatsApp account. */
  available: boolean;
  numbers: string[];
  /** Latest delivery or save result for display. */
  message: string;
}

export type StreamSource = 'wearable' | 'phone';
export type BackendMode = 'desktop' | 'cloud';

export const MAX_WHATSAPP_NUMBERS = 5;
export const WHATSAPP_NUMBER_PATTERN = /^\+[1-9][0-9]{7,14}$/;
const BACKEND_KEY = 'accessible-ai-backend';
const KNOWLEDGE_CHUNK = 256 * 1024;

function accessToken(): string {
  return new URLSearchParams(window.location.search).get('token') ?? '';
}

function socketUrl(options: { preview: boolean; backend: BackendMode }): string {
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
  const params = new URLSearchParams();
  if (options.preview) params.set('preview', '1');
  const token = accessToken();
  if (token) params.set('token', token);
  if (options.backend === 'cloud') params.set('backend', 'cloud');
  return `${scheme}://${window.location.host}/ws?${params}`;
}

/** Link another phone opens to become the camera (phone-camera.html). */
export function phoneCameraLink(backend: BackendMode): string {
  const url = new URL('/phone-camera.html', window.location.href);
  const token = accessToken();
  if (token) url.searchParams.set('token', token);
  url.searchParams.set('backend', backend);
  return url.href;
}

export interface SendResult {
  /** Photos the PC accepted and started answering. */
  sent: string[];
  /** A readable explanation when sending or answering failed; empty on success. */
  error: string;
}

/** Turns raw socket/server/provider errors into a sentence that says what to do next. */
export function friendlyError(raw: string): string {
  const text = (raw || '').trim();
  const lower = text.toLowerCase();
  if (!text) return 'Something went wrong while the AI was reading the photo. Please try again.';
  if (lower.includes('timed out waiting for the pc'))
    return 'The PC did not respond in time. Check that the Accessible AI app is running on the PC, then try again.';
  if (lower.includes('connection lost') || lower.includes('connector is offline') || lower.includes('could not reach'))
    return 'Cannot reach the PC right now. Check that the app and the relay are running, then try again.';
  if (lower.includes('unauthorized') || lower.includes('401'))
    return 'The PC rejected the access token. Open the page again with the correct ?token=… link.';
  if (lower.includes('rate limit') || lower.includes('quota') || lower.includes('usage limit'))
    return `The AI service is out of quota or rate limited. Wait a few minutes and try again. (${text})`;
  if (lower.includes('timeout') || lower.includes('timed out'))
    return `The AI took too long to answer. Try again with a clearer or smaller photo. (${text})`;
  return text;
}

export function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1] ?? '');
    reader.onerror = () => reject(new Error('Unable to read this file.'));
    reader.readAsDataURL(blob);
  });
}

interface Waiter {
  expectedType: string;
  resolve: () => void;
  reject: (error: Error) => void;
}

export function useBackend() {
  const [connected, setConnected] = useState(false);
  const [backendMode, setBackendModeState] = useState<BackendMode>('desktop');
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const [photos, setPhotos] = useState<GalleryPhoto[]>([]);
  const [fullImages, setFullImages] = useState<Record<string, string>>({});
  const [streamFrame, setStreamFrame] = useState<string | null>(null);
  const [phoneConnected, setPhoneConnected] = useState(false);
  const [lastError, setLastError] = useState('');
  const [knowledge, setKnowledge] = useState<KnowledgeStatus>({
    loaded: false,
    documents: [],
    excerpts: 0,
  });
  const [knowledgeBusy, setKnowledgeBusy] = useState(false);
  const [whatsapp, setWhatsapp] = useState<WhatsAppState>({
    available: false,
    numbers: [],
    message: 'Checking WhatsApp settings...',
  });

  const socketRef = useRef<WebSocket | null>(null);
  const whatsappSocketRef = useRef<WebSocket | null>(null);
  const waiterRef = useRef<Waiter | null>(null);
  const photosRef = useRef<GalleryPhoto[]>([]);
  const statusRef = useRef<ServerStatus | null>(null);
  const modeRef = useRef<BackendMode>('desktop');
  const errorRef = useRef('');
  const streamRef = useRef<{ enabled: boolean; source: StreamSource }>({
    enabled: false,
    source: 'wearable',
  });
  photosRef.current = photos;
  statusRef.current = status;

  const send = useCallback((message: object): boolean => {
    const socket = socketRef.current;
    if (socket?.readyState !== WebSocket.OPEN) return false;
    socket.send(JSON.stringify(message));
    return true;
  }, []);

  const setBackendMode = useCallback((mode: BackendMode) => {
    modeRef.current = mode;
    setBackendModeState(mode);
    try {
      localStorage.setItem(BACKEND_KEY, mode);
    } catch {
      // Storage can be blocked; the mode then lasts for this page load only.
    }
  }, []);

  // Main viewer socket: status, gallery, camera stream, knowledge base.
  useEffect(() => {
    try {
      if (localStorage.getItem(BACKEND_KEY) === 'cloud') {
        modeRef.current = 'cloud';
        setBackendModeState('cloud');
      }
    } catch {
      // Ignore blocked storage.
    }
    let closed = false;
    let reconnect: ReturnType<typeof setTimeout> | undefined;

    const connect = () => {
      const socket = new WebSocket(socketUrl({ preview: true, backend: modeRef.current }));
      socketRef.current = socket;
      socket.onopen = () => {
        setConnected(true);
        socket.send(JSON.stringify({ type: 'knowledge_status' }));
        socket.send(JSON.stringify({ type: 'gallery_list' }));
        socket.send(JSON.stringify({ type: 'camera_presence_request' }));
        if (streamRef.current.enabled) {
          socket.send(JSON.stringify({ type: 'stream_subscribe', ...streamRef.current }));
        }
      };
      socket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        switch (message.type) {
          case 'status':
            if (message.backend === 'cloud' && modeRef.current !== 'cloud') setBackendMode('cloud');
            setStatus({
              phase: message.phase,
              message: message.message,
              position: message.position,
              total: message.total,
            });
            break;
          case 'gallery_list':
            setPhotos(message.photos);
            break;
          case 'gallery_photo':
            setFullImages((prev) => ({ ...prev, [message.id]: `data:image/jpeg;base64,${message.data}` }));
            break;
          case 'camera_presence':
            setPhoneConnected(message.phone_connected);
            break;
          case 'stream_frame':
            setStreamFrame(`data:image/jpeg;base64,${message.data}`);
            break;
          case 'knowledge_status':
            setKnowledge({ loaded: true, documents: message.documents, excerpts: message.excerpts });
            setKnowledgeBusy(false);
            if (waiterRef.current?.expectedType === 'knowledge_status') {
              const waiter = waiterRef.current;
              waiterRef.current = null;
              waiter.resolve();
            }
            break;
          case 'knowledge_ack':
            if (waiterRef.current?.expectedType === 'knowledge_ack') {
              const waiter = waiterRef.current;
              waiterRef.current = null;
              waiter.resolve();
            }
            break;
          case 'error':
            if (waiterRef.current) {
              const waiter = waiterRef.current;
              waiterRef.current = null;
              waiter.reject(new Error(message.message));
            } else {
              errorRef.current = message.message;
              setLastError(message.message);
            }
            break;
          default:
            break;
        }
      };
      socket.onclose = () => {
        setConnected(false);
        setStreamFrame(null);
        if (waiterRef.current) {
          const waiter = waiterRef.current;
          waiterRef.current = null;
          waiter.reject(new Error('Connection lost. Reconnect and try again.'));
        }
        if (!closed) reconnect = setTimeout(connect, 2000);
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(reconnect);
      socketRef.current?.close();
    };
  }, [setBackendMode]);

  // WhatsApp lives on the PC only, so it always uses its own desktop-backend socket.
  useEffect(() => {
    let closed = false;
    let reconnect: ReturnType<typeof setTimeout> | undefined;
    const connect = () => {
      const socket = new WebSocket(socketUrl({ preview: true, backend: 'desktop' }));
      whatsappSocketRef.current = socket;
      socket.onopen = () => socket.send(JSON.stringify({ type: 'whatsapp_config' }));
      socket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        if (message.type === 'whatsapp_config') {
          setWhatsapp({
            available: message.available === true,
            numbers: message.numbers,
            message: message.available
              ? `${message.numbers.length} WhatsApp number${message.numbers.length === 1 ? '' : 's'} saved on the PC.`
              : 'WhatsApp delivery needs the hosted PC connection and its linked WhatsApp account.',
          });
        } else if (message.type === 'whatsapp_delivery') {
          const text =
            message.state === 'sent'
              ? `Photo and link sent to ${message.number}.`
              : message.state === 'sending'
                ? `Sending photo and link to ${message.number}...`
                : message.state === 'skipped'
                  ? `Skipped ${message.number} because the photo was removed.`
                  : `Could not send to ${message.number}. ${message.message ?? ''}`;
          setWhatsapp((prev) => ({ ...prev, message: text }));
        } else if (message.type === 'error') {
          setWhatsapp((prev) => ({ ...prev, message: message.message }));
        }
      };
      socket.onclose = () => {
        setWhatsapp((prev) => ({
          ...prev,
          available: false,
          message: 'PC connection unavailable for WhatsApp.',
        }));
        if (!closed) reconnect = setTimeout(connect, 3000);
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(reconnect);
      whatsappSocketRef.current?.close();
    };
  }, []);

  const subscribeStream = useCallback(
    (enabled: boolean, source: StreamSource) => {
      streamRef.current = { enabled, source };
      setStreamFrame(null);
      send({ type: 'stream_subscribe', enabled, source });
    },
    [send]
  );

  const requestPhoneCapture = useCallback(() => send({ type: 'capture_request', source: 'phone' }), [send]);
  const fetchFullImage = useCallback((id: string) => send({ type: 'gallery_get', id }), [send]);
  const removePhoto = useCallback((id: string) => send({ type: 'gallery_remove', id }), [send]);
  /** Marks a finished answer as read; the gallery then shows the photo as Finished. */
  const finishPhoto = useCallback((id: string) => send({ type: 'gallery_finish', id }), [send]);

  const waitFor = useCallback(async (done: () => boolean, timeoutMs: number) => {
    const deadline = Date.now() + timeoutMs;
    while (!done()) {
      if (Date.now() > deadline) throw new Error('Timed out waiting for the PC.');
      await new Promise((resolve) => setTimeout(resolve, 150));
    }
  }, []);

  /**
   * Sends pending gallery photos to AI one at a time. The backend answers one photo per
   * request, so several photos become several chats.
   */
  const sendPhotosToAi = useCallback(
    async (ids: string[]): Promise<SendResult> => {
      const sent: string[] = [];
      let failure = '';
      setLastError('');
      // On the PC several photos become ONE chat; the cloud fallback has no groups, so there
      // each photo is sent on its own.
      const batches = modeRef.current === 'cloud' ? ids.map((id) => [id]) : [ids];
      for (const batch of batches) {
        const id = batch[0];
        try {
          await waitFor(() => !['generating', 'typing'].includes(statusRef.current?.phase ?? ''), 240_000);
          const accepted =
            batch.length === 1
              ? send({ type: 'gallery_like', id })
              : send({ type: 'gallery_like_many', ids: batch });
          if (!accepted) throw new Error('Connection lost. Try again.');
          errorRef.current = '';
          // The gallery update that marks the photo as Processing arrives after the like is
          // accepted. Wait for it (or for a rejection) before waiting for the answer.
          await waitFor(() => {
            const photo = photosRef.current.find((item) => item.id === id);
            if (errorRef.current) throw new Error(errorRef.current);
            return !photo || photo.state !== 'Pending';
          }, 20_000);
          sent.push(...batch);
          // Wait for this photo's answer (or failure, which returns it to Pending).
          await waitFor(() => {
            const photo = photosRef.current.find((item) => item.id === id);
            return !photo || photo.ai_status !== 'processing';
          }, 400_000);
          const result = photosRef.current.find((item) => item.id === id);
          if (result?.error) throw new Error(result.error);
        } catch (error) {
          failure = friendlyError(error instanceof Error ? error.message : String(error));
          setLastError(failure);
          break;
        }
      }
      return { sent, error: failure };
    },
    [send, waitFor]
  );

  /**
   * Adds images to the PC gallery as Pending photos. Viewer sockets cannot add photos, so this
   * uses a short-lived camera-role socket, like the phone camera page does.
   */
  const uploadToGallery = useCallback(async (blobs: Blob[]): Promise<void> => {
    const socket = new WebSocket(socketUrl({ preview: false, backend: modeRef.current }));
    try {
      await new Promise<void>((resolve, reject) => {
        socket.onopen = () => resolve();
        socket.onerror = () => reject(new Error('Could not reach the PC to upload the photo.'));
      });
      for (const blob of blobs) {
        const data = await blobToBase64(blob);
        await new Promise<void>((resolve, reject) => {
          socket.onmessage = (event) => {
            const message = JSON.parse(event.data);
            if (message.type === 'gallery_captured') resolve();
            else if (message.type === 'error') reject(new Error(message.message));
          };
          socket.onclose = () => reject(new Error('Connection lost during upload.'));
          socket.send(JSON.stringify({ type: 'capture_photo', data }));
        });
      }
    } catch (error) {
      throw new Error(friendlyError(error instanceof Error ? error.message : String(error)));
    } finally {
      socket.onclose = null;
      socket.close();
    }
  }, []);

  const requestKnowledge = useCallback(
    (message: object, expectedType: 'knowledge_ack' | 'knowledge_status') =>
      new Promise<void>((resolve, reject) => {
        if (waiterRef.current) return reject(new Error('A document upload is already in progress.'));
        waiterRef.current = { expectedType, resolve, reject };
        if (!send(message)) {
          waiterRef.current = null;
          reject(new Error('Connection lost. Reconnect and try again.'));
        }
      }),
    [send]
  );

  /** Replaces the whole knowledge base (the backend has no add-one or remove-one). */
  const replaceKnowledge = useCallback(
    async (files: File[], onProgress: (text: string) => void) => {
      setKnowledgeBusy(true);
      try {
        await requestKnowledge({ type: 'knowledge_begin' }, 'knowledge_ack');
        for (const [index, file] of files.entries()) {
          const name = file.webkitRelativePath || file.name;
          onProgress(`Uploading ${index + 1} of ${files.length}: ${name}`);
          await requestKnowledge({ type: 'knowledge_file_begin', name }, 'knowledge_ack');
          for (let offset = 0; offset < file.size; offset += KNOWLEDGE_CHUNK) {
            const data = await blobToBase64(file.slice(offset, offset + KNOWLEDGE_CHUNK));
            await requestKnowledge({ type: 'knowledge_chunk', data }, 'knowledge_ack');
          }
          await requestKnowledge({ type: 'knowledge_file_end' }, 'knowledge_ack');
        }
        await requestKnowledge({ type: 'knowledge_commit' }, 'knowledge_status');
      } finally {
        setKnowledgeBusy(false);
      }
    },
    [requestKnowledge]
  );

  const clearKnowledge = useCallback(async () => {
    setKnowledgeBusy(true);
    try {
      await requestKnowledge({ type: 'knowledge_clear' }, 'knowledge_status');
    } finally {
      setKnowledgeBusy(false);
    }
  }, [requestKnowledge]);

  const saveWhatsAppNumbers = useCallback((numbers: string[]): boolean => {
    const socket = whatsappSocketRef.current;
    if (socket?.readyState !== WebSocket.OPEN) return false;
    socket.send(JSON.stringify({ type: 'whatsapp_set', numbers }));
    setWhatsapp((prev) => ({ ...prev, message: 'Saving recipients...' }));
    return true;
  }, []);

  return {
    connected,
    backendMode,
    switchToPc: () => {
      setBackendMode('desktop');
      setPhotos([]);
      socketRef.current?.close();
    },
    status,
    photos,
    fullImages,
    streamFrame,
    phoneConnected,
    lastError,
    clearError: () => setLastError(''),
    knowledge,
    knowledgeBusy,
    whatsapp,
    subscribeStream,
    requestPhoneCapture,
    fetchFullImage,
    removePhoto,
    finishPhoto,
    sendPhotosToAi,
    uploadToGallery,
    replaceKnowledge,
    clearKnowledge,
    saveWhatsAppNumbers,
  };
}

export type Backend = ReturnType<typeof useBackend>;
