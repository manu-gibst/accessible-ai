'use client';

/**
 * Connection to the Accessible AI Python app (accessible_ai/server.py), over the same
 * /ws WebSocket protocol the legacy page (classic.html) uses. Nothing here is a placeholder.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { resizeForUpload } from './resize';
import {
  applyPairingMessage,
  INITIAL_PAIRING,
  isAccessRemoved,
  type PairingState,
} from './pairing';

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
  /** On the first photo of a multi-photo chat: every photo in it, in order. */
  photo_ids?: string[];
  /** On the other photos of a multi-photo chat: the first photo, which holds the chat. */
  merged_into?: string;
  /** Follow-up questions and their answers, in order, on the photo that holds the chat. */
  turns?: { question: string; answer: string; at: string }[];
  /** A follow-up question the AI is still answering. */
  pending_question?: string;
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
  slides: number;
  sections: number;
}

export interface WhatsAppState {
  /** Needs the hosted PC connection (token) and a linked WhatsApp account. */
  available: boolean;
  numbers: string[];
  /** Latest delivery or save result for display. */
  message: string;
}

export type StreamSource = 'phone';

/**
 * Latest live check of the camera preview for a paper page (accessible_ai/page_check.py).
 * `corners` are the page's four corners as fractions of the frame the PC checked, clockwise
 * from the corner nearest the top-left; null means no page with four visible corners.
 * `source` says which preview it belongs to ('device' is this browser's own camera).
 */
export interface PageLive {
  source: StreamSource | 'device';
  corners: [number, number][] | null;
  /** Browser time the result arrived, to hide an outline when results stop coming. */
  at: number;
}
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

export function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1] ?? '');
    reader.onerror = () => reject(new Error('Unable to read this file.'));
    reader.readAsDataURL(blob);
  });
}

export interface ProviderOption {
  id: string;
  label: string;
  available: boolean;
  reason: string;
}

export interface ProviderState {
  connected: boolean;
  selected: string;
  providers: ProviderOption[];
  message: string;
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
  const [pageLive, setPageLive] = useState<PageLive | null>(null);
  const [phoneConnected, setPhoneConnected] = useState(false);
  const [lastError, setLastError] = useState('');
  const [pairing, setPairing] = useState<PairingState>(INITIAL_PAIRING);
  const [accessRemoved, setAccessRemoved] = useState(false);
  const [knowledge, setKnowledge] = useState<KnowledgeStatus>({
    loaded: false,
    documents: [],
    excerpts: 0,
    slides: 0,
    sections: 0,
  });
  const [knowledgeBusy, setKnowledgeBusy] = useState(false);
  const [whatsapp, setWhatsapp] = useState<WhatsAppState>({
    available: false,
    numbers: [],
    message: 'Checking WhatsApp settings...',
  });

  const [provider, setProvider] = useState<ProviderState>({
    connected: false,
    selected: 'auto',
    providers: [],
    message: 'Checking AI providers...',
  });

  const socketRef = useRef<WebSocket | null>(null);
  const knowledgeProgressRef = useRef<((text: string) => void) | null>(null);
  const providerSocketRef = useRef<WebSocket | null>(null);
  const whatsappSocketRef = useRef<WebSocket | null>(null);
  const waiterRef = useRef<Waiter | null>(null);
  const photosRef = useRef<GalleryPhoto[]>([]);
  const statusRef = useRef<ServerStatus | null>(null);
  const modeRef = useRef<BackendMode>('desktop');
  const errorRef = useRef('');
  const pairingRef = useRef<PairingState>(INITIAL_PAIRING);
  pairingRef.current = pairing;
  const streamRef = useRef<{ enabled: boolean; source: StreamSource }>({
    enabled: false,
    source: 'phone',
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
          case 'page_live':
            setPageLive({ source: message.source, corners: message.corners, at: Date.now() });
            break;
          case 'knowledge_progress':
            knowledgeProgressRef.current?.(`Preparing slide pictures: ${message.done} of ${message.total}`);
            break;
          case 'knowledge_status':
            setKnowledge({
              loaded: true,
              documents: message.documents,
              excerpts: message.excerpts,
              slides: message.slides ?? 0,
              sections: message.sections ?? 0,
            });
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
          case 'pairing_link':
            setPairing((prev) =>
              applyPairingMessage(prev, message, {
                origin: window.location.origin,
                legacyLink: phoneCameraLink(modeRef.current),
              })
            );
            break;
          case 'error':
            if (pairingRef.current.pending) {
              // The PC app has no accounts, so it answers a pairing request with an error.
              setPairing((prev) =>
                applyPairingMessage(prev, message, {
                  origin: window.location.origin,
                  legacyLink: phoneCameraLink(modeRef.current),
                })
              );
            } else if (waiterRef.current) {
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
      socket.onclose = (event) => {
        if (isAccessRemoved(event)) {
          closed = true;
          setAccessRemoved(true);
        }
        setConnected(false);
        setStreamFrame(null);
        setPageLive(null);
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

  // The provider choice lives on the PC only, so it also uses the desktop-backend socket.
  useEffect(() => {
    let closed = false;
    let reconnect: ReturnType<typeof setTimeout> | undefined;
    const connect = () => {
      const socket = new WebSocket(socketUrl({ preview: true, backend: 'desktop' }));
      providerSocketRef.current = socket;
      socket.onopen = () => socket.send(JSON.stringify({ type: 'provider_config' }));
      socket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        if (message.type === 'provider_config') {
          setProvider({
            connected: true,
            selected: message.selected,
            providers: message.providers,
            message: '',
          });
        } else if (message.type === 'error') {
          setProvider((prev) => ({ ...prev, message: message.message }));
        }
      };
      socket.onclose = (event) => {
        if (isAccessRemoved(event)) {
          closed = true;
          setAccessRemoved(true);
        }
        setProvider((prev) => ({
          ...prev,
          connected: false,
          message: 'PC connection unavailable for AI provider settings.',
        }));
        if (!closed) reconnect = setTimeout(connect, 3000);
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(reconnect);
      providerSocketRef.current?.close();
    };
  }, []);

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
      socket.onclose = (event) => {
        if (isAccessRemoved(event)) {
          closed = true;
          setAccessRemoved(true);
        }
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
      setPageLive(null);
      send({ type: 'stream_subscribe', enabled, source });
    },
    [send]
  );

  /** Send one small JPEG (base64, at most 640 x 480) of this browser's camera for a page check. */
  const probePage = useCallback((data: string) => send({ type: 'page_probe', data }), [send]);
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
   * Sends pending gallery photos to AI as one chat: one Claude Code session, one answer. The
   * first id holds the chat. Resolves to the ids sent, or [] if the PC refused them.
   */
  const sendPhotosToAi = useCallback(
    async (ids: string[]): Promise<string[]> => {
      setLastError('');
      const first = ids[0];
      try {
        await waitFor(() => !['generating', 'typing'].includes(statusRef.current?.phase ?? ''), 240_000);
        errorRef.current = '';
        if (!send({ type: 'gallery_like', ids })) throw new Error('Connection lost. Try again.');
        // The gallery update that marks the photo as Processing arrives after the request is
        // accepted. Wait for it (or for a rejection) before waiting for the answer.
        await waitFor(() => {
          const photo = photosRef.current.find((item) => item.id === first);
          if (errorRef.current) throw new Error(errorRef.current);
          return !photo || photo.state !== 'Pending';
        }, 20_000);
        // Wait for the answer (or a failure, which returns every photo to Pending).
        await waitFor(() => {
          const photo = photosRef.current.find((item) => item.id === first);
          return !photo || photo.ai_status !== 'processing';
        }, 400_000);
        const result = photosRef.current.find((item) => item.id === first);
        if (result?.error) throw new Error(result.error);
        return ids;
      } catch (error) {
        setLastError(error instanceof Error ? error.message : String(error));
        return [];
      }
    },
    [send, waitFor]
  );

  /**
   * Asks one more question in a finished chat. Resolves true once the PC has accepted it (the
   * photo then carries `pending_question` until the answer arrives), or false if it refused.
   */
  const sendFollowUp = useCallback(
    async (id: string, text: string): Promise<boolean> => {
      setLastError('');
      errorRef.current = '';
      try {
        if (!send({ type: 'gallery_follow_up', id, text })) throw new Error('Connection lost. Try again.');
        await waitFor(() => {
          if (errorRef.current) throw new Error(errorRef.current);
          const photo = photosRef.current.find((item) => item.id === id);
          return Boolean(photo?.pending_question) || (photo?.turns?.length ?? 0) > 0;
        }, 20_000);
        return true;
      } catch (error) {
        setLastError(error instanceof Error ? error.message : String(error));
        return false;
      }
    },
    [send, waitFor]
  );

  /**
   * Adds images to the gallery as Pending photos over a short-lived viewer socket (the server
   * accepts capture_photo from viewers, so no camera registration is needed). Photos are shrunk
   * to the size the server keeps before sending.
   */
  const uploadToGallery = useCallback(async (blobs: Blob[]): Promise<void> => {
    const socket = new WebSocket(socketUrl({ preview: true, backend: modeRef.current }));
    try {
      await new Promise<void>((resolve, reject) => {
        socket.onopen = () => resolve();
        socket.onerror = () => reject(new Error('Could not reach the PC to upload the photo.'));
      });
      for (const blob of blobs) {
        const data = await blobToBase64(await resizeForUpload(blob));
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
    } finally {
      socket.onclose = null;
      socket.close();
    }
  }, []);

  /** Asks the server for a one-time link that turns another phone into the camera. */
  const requestPairing = useCallback(() => {
    setPairing({ link: null, pending: true });
    if (!send({ type: 'pairing_request' })) {
      setPairing(INITIAL_PAIRING);
      setLastError('Connection lost. Try again.');
    }
  }, [send]);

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
        onProgress('Checking the knowledge pack...');
        knowledgeProgressRef.current = onProgress;
        await requestKnowledge({ type: 'knowledge_commit' }, 'knowledge_status');
      } finally {
        knowledgeProgressRef.current = null;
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

  const selectProvider = useCallback((id: string): boolean => {
    const socket = providerSocketRef.current;
    if (socket?.readyState !== WebSocket.OPEN) return false;
    socket.send(JSON.stringify({ type: 'provider_set', provider: id }));
    return true;
  }, []);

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
    pageLive,
    phoneConnected,
    lastError,
    pairingLink: pairing.link,
    pairingPending: pairing.pending,
    requestPairing,
    accessRemoved,
    clearError: () => setLastError(''),
    knowledge,
    knowledgeBusy,
    whatsapp,
    provider,
    selectProvider,
    subscribeStream,
    probePage,
    requestPhoneCapture,
    fetchFullImage,
    removePhoto,
    finishPhoto,
    sendPhotosToAi,
    sendFollowUp,
    uploadToGallery,
    replaceKnowledge,
    clearKnowledge,
    saveWhatsAppNumbers,
  };
}

export type Backend = ReturnType<typeof useBackend>;
