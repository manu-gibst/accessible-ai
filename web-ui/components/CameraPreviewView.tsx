'use client';

import { useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  Camera,
  History,
  ImagePlus,
  Loader2,
  Send,
  ScanLine,
  Settings,
  Trash2,
} from 'lucide-react';
import { CAMERA_SOURCE_LABELS } from '@/lib/camera-sources';
import type { Backend } from '@/lib/backend';
import type { CameraSourceOption } from '@/lib/types';
import { PageOutline } from './PageOutline';

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
/** The outline is hidden when no page check has arrived for this long (stream stopped, PC busy). */
const OUTLINE_STALE_MS = 2500;
/** This browser's own camera is checked about twice a second, on frames of at most 640 x 480. */
const PROBE_INTERVAL_MS = 500;
const PROBE_MAX_WIDTH = 640;
const PROBE_MAX_HEIGHT = 480;

interface CameraPreviewViewProps {
  backend: Backend;
  isSending: boolean;
  chatCount: number;
  cameraSource: CameraSourceOption;
  onOpenChats: () => void;
  onOpenSettings: () => void;
  /** Ids of pending gallery photos, oldest first. */
  onSendCollected: (photoIds: string[]) => void;
  modeSwitchSlot: React.ReactNode;
}

export function CameraPreviewView({
  backend,
  isSending,
  chatCount,
  cameraSource,
  onOpenChats,
  onOpenSettings,
  onSendCollected,
  modeSwitchSlot,
}: CameraPreviewViewProps) {
  const [isSnapping, setIsSnapping] = useState(false);
  const [flashActive, setFlashActive] = useState(false);
  const [notice, setNotice] = useState('');
  const [deviceCameraError, setDeviceCameraError] = useState('');
  const fileInputRef = useRef<HTMLInputElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const imageRef = useRef<HTMLImageElement>(null);
  const previewRef = useRef<HTMLDivElement>(null);
  const [previewBox, setPreviewBox] = useState({ width: 0, height: 0 });
  const [staleOutlineAt, setStaleOutlineAt] = useState<number | null>(null);

  const { subscribeStream, connected, probePage, pageLive } = backend;

  // Collected pictures are the photos waiting on the PC (state Pending), oldest first.
  const collected = backend.photos.filter((photo) => photo.state === 'Pending').reverse();
  const latestCollected = collected[collected.length - 1] ?? null;

  const sourceLabel = CAMERA_SOURCE_LABELS[cameraSource];
  const streamSource =
    cameraSource === 'wearable' ? 'wearable' : cameraSource === 'paired-phone' ? 'phone' : null;

  // Ask the PC for the live preview of the chosen source while this screen is open.
  useEffect(() => {
    if (!streamSource || !connected) return;
    subscribeStream(true, streamSource);
    return () => subscribeStream(false, streamSource);
  }, [streamSource, connected, subscribeStream]);

  // "This device camera" uses the browser's own camera for the preview.
  useEffect(() => {
    if (cameraSource !== 'device-camera') return;
    let stream: MediaStream | null = null;
    let cancelled = false;
    setDeviceCameraError('');
    navigator.mediaDevices
      ?.getUserMedia({ video: { facingMode: 'environment' }, audio: false })
      .then((media) => {
        if (cancelled) return media.getTracks().forEach((track) => track.stop());
        stream = media;
        if (videoRef.current) videoRef.current.srcObject = media;
      })
      .catch(() =>
        setDeviceCameraError(
          'This device camera is unavailable. Allow camera access, and use HTTPS if the page is on a network address.'
        )
      );
    return () => {
      cancelled = true;
      stream?.getTracks().forEach((track) => track.stop());
    };
  }, [cameraSource]);

  // Follow the size of the preview box so the outline can be mapped onto the cropped frame.
  useEffect(() => {
    const element = previewRef.current;
    if (!element) return;
    const update = () => setPreviewBox({ width: element.clientWidth, height: element.clientHeight });
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // The PC cannot see this browser's camera, so send it a small frame now and then. Only the
  // PC app can check pages (the cloud fallback cannot).
  useEffect(() => {
    if (cameraSource !== 'device-camera' || deviceCameraError || !connected) return;
    if (backend.backendMode !== 'desktop') return;
    const canvas = document.createElement('canvas');
    const timer = setInterval(() => {
      const video = videoRef.current;
      if (!video || !video.videoWidth || document.hidden) return;
      const scale = Math.min(1, PROBE_MAX_WIDTH / video.videoWidth, PROBE_MAX_HEIGHT / video.videoHeight);
      canvas.width = Math.max(1, Math.floor(video.videoWidth * scale));
      canvas.height = Math.max(1, Math.floor(video.videoHeight * scale));
      canvas.getContext('2d')?.drawImage(video, 0, 0, canvas.width, canvas.height);
      const encoded = canvas.toDataURL('image/jpeg', 0.6).split(',')[1];
      if (encoded) probePage(encoded);
    }, PROBE_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [cameraSource, deviceCameraError, connected, backend.backendMode, probePage]);

  // Hide the outline when results stop arriving, instead of leaving an old one on screen.
  useEffect(() => {
    if (!pageLive?.corners) return;
    const arrived = pageLive.at;
    const timer = setTimeout(() => setStaleOutlineAt(arrived), OUTLINE_STALE_MS);
    return () => clearTimeout(timer);
  }, [pageLive]);

  const liveSource =
    cameraSource === 'wearable' ? 'wearable' : cameraSource === 'paired-phone' ? 'phone' : 'device';
  const outlineMedia =
    cameraSource === 'device-camera'
      ? { width: videoRef.current?.videoWidth ?? 0, height: videoRef.current?.videoHeight ?? 0 }
      : { width: imageRef.current?.naturalWidth ?? 0, height: imageRef.current?.naturalHeight ?? 0 };
  const pageCorners =
    pageLive &&
    pageLive.corners &&
    pageLive.source === liveSource &&
    pageLive.at !== staleOutlineAt &&
    (cameraSource === 'device-camera' ? !deviceCameraError : Boolean(backend.streamFrame))
      ? pageLive.corners
      : null;

  const phoneReady = cameraSource !== 'paired-phone' || backend.phoneConnected;
  const hasPreview =
    cameraSource === 'device-camera' ? !deviceCameraError : Boolean(backend.streamFrame);
  const canSnap =
    connected &&
    !isSnapping &&
    !isSending &&
    (cameraSource === 'paired-phone'
      ? backend.phoneConnected
      : cameraSource === 'device-camera'
        ? hasPreview
        : false); // The wearable is triggered by its own button.

  const handleFilesChange = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = '';
    if (files.length === 0) return;
    const tooLarge = files.find((file) => file.size > MAX_UPLOAD_BYTES);
    if (tooLarge) {
      setNotice(`${tooLarge.name} is over 10 MB. Choose a smaller photo.`);
      return;
    }
    setNotice('Adding pictures...');
    try {
      await backend.uploadToGallery(files);
      setNotice('');
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not add the pictures.');
    }
  };

  const flash = () => {
    setFlashActive(true);
    setTimeout(() => setFlashActive(false), 140);
  };

  const handleSnapClick = async () => {
    if (!canSnap) return;
    setNotice('');
    setIsSnapping(true);
    flash();
    try {
      if (cameraSource === 'paired-phone') {
        backend.requestPhoneCapture();
        // The phone sends the photo to the PC gallery, which updates the count below.
        await new Promise((resolve) => setTimeout(resolve, 600));
      } else if (cameraSource === 'device-camera') {
        const video = videoRef.current;
        if (!video || !video.videoWidth) throw new Error('The camera is not ready yet.');
        const canvas = document.createElement('canvas');
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        canvas.getContext('2d')?.drawImage(video, 0, 0);
        const blob = await new Promise<Blob | null>((resolve) =>
          canvas.toBlob(resolve, 'image/jpeg', 0.92)
        );
        if (!blob) throw new Error('Could not capture a picture.');
        await backend.uploadToGallery([blob]);
      }
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not capture a picture.');
    } finally {
      setIsSnapping(false);
    }
  };

  const handleClearCollection = () => {
    if (isSending) return;
    collected.forEach((photo) => backend.removePhoto(photo.id));
  };

  const handleSendCollectionClick = () => {
    if (isSending || collected.length === 0) return;
    onSendCollected(collected.map((photo) => photo.id));
  };

  const serverMessage =
    backend.status && backend.status.phase !== 'idle' ? backend.status.message : '';
  const hintText = isSending
    ? 'Sending pictures to AI...'
    : notice ||
      backend.lastError ||
      (collected.length > 0
        ? `${collected.length} ${collected.length === 1 ? 'picture' : 'pictures'} collected · Tap thumbnail to send to AI`
        : !connected
          ? 'Connecting to the PC...'
          : cameraSource === 'wearable'
            ? 'Press the wearable button to take a picture'
            : cameraSource === 'paired-phone' && !phoneReady
              ? 'Open the phone camera link from Settings on the other phone'
              : serverMessage || 'Tap Snap to collect pictures');

  return (
    <section
      aria-label="Camera preview"
      className="flex h-dvh max-h-dvh w-full flex-col justify-between gap-3 overflow-hidden border-4 border-transparent p-2.5 transition-colors duration-150 sm:p-4 lg:mx-auto lg:max-w-5xl lg:gap-4 lg:py-5"
    >
      <div
        ref={previewRef}
        className="relative flex min-h-0 flex-1 w-full items-center justify-center overflow-hidden rounded-3xl border-2 border-[#2E3444] bg-[#11141B]"
      >
        {cameraSource === 'device-camera' && !deviceCameraError ? (
          <video
            ref={videoRef}
            autoPlay
            playsInline
            muted
            aria-label="Live view from this device camera"
            className="absolute inset-0 h-full w-full object-cover"
          />
        ) : backend.streamFrame && streamSource ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            ref={imageRef}
            src={backend.streamFrame}
            alt="Live camera view"
            className="absolute inset-0 h-full w-full object-cover"
          />
        ) : (
          <div className="flex flex-col items-center justify-center gap-3 p-8 text-center">
            <Camera className="h-12 w-12 text-[#FACC15]" aria-hidden="true" />
            <p className="text-base font-semibold text-[#F8FAFC]">
              {deviceCameraError ? 'Camera unavailable' : 'Waiting for the camera'}
            </p>
            <p className="max-w-sm text-sm text-[#CBD5E1]">
              {deviceCameraError ||
                (cameraSource === 'wearable'
                  ? 'Waiting for the wearable camera stream. Press its button to save a photo.'
                  : 'Waiting for the other phone. Open its camera link from Settings.')}
            </p>
          </div>
        )}

        {pageCorners && (
          <PageOutline
            corners={pageCorners}
            mediaWidth={outlineMedia.width}
            mediaHeight={outlineMedia.height}
            boxWidth={previewBox.width}
            boxHeight={previewBox.height}
          />
        )}

        {/* Top measured contrast scrim for overlay controls */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 top-0 h-24 bg-gradient-to-b from-black/85 via-black/40 to-transparent"
        />

        {/* Top Overlay Controls */}
        <div className="absolute left-3 right-3 top-3 z-10 flex items-center justify-between gap-2 sm:left-4 sm:right-4 sm:top-4">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              aria-label="Load images into collection"
              className="flex min-h-[48px] min-w-[48px] items-center justify-center gap-2 rounded-xl border-2 border-[#2E3444] bg-[#090A0D]/85 px-3 text-sm font-semibold text-[#F8FAFC] backdrop-blur-sm whitespace-nowrap shrink-0 transition-colors duration-150 hover:border-[#FACC15] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
            >
              <ImagePlus className="h-5 w-5" aria-hidden="true" />
              <span className="hidden sm:inline">Load Image</span>
            </button>

            {/* Page indicator: shown only while the PC sees a page with all four corners. It never
                stops Snap, and nothing is shown when no page is found. */}
            {pageCorners && (
              <span className="flex min-h-[48px] items-center gap-1.5 rounded-xl border-2 border-[#22C55E] bg-[#052E16]/90 px-3 text-xs font-bold text-[#BBF7D0] backdrop-blur-sm whitespace-nowrap shrink-0">
                <ScanLine className="h-5 w-5" aria-hidden="true" />
                <span className="hidden sm:inline">Page detected</span>
              </span>
            )}
            <span className="sr-only" role="status" aria-live="polite">
              {pageCorners ? 'Page detected' : ''}
            </span>

            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              multiple
              onChange={handleFilesChange}
              className="sr-only"
              aria-label="Upload multiple images"
            />
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onOpenChats}
              aria-label={`Open all AI chats (${chatCount})`}
              className="flex min-h-[48px] items-center justify-center gap-2 rounded-xl border-2 border-[#2E3444] bg-[#090A0D]/85 px-3.5 text-sm font-bold text-[#F8FAFC] backdrop-blur-sm whitespace-nowrap shrink-0 transition-colors duration-150 hover:border-[#FACC15] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
            >
              <History className="h-5 w-5 text-[#FACC15]" aria-hidden="true" />
              <span className="tabular-nums">Chats ({chatCount})</span>
            </button>

            <button
              type="button"
              onClick={onOpenSettings}
              aria-label="Open settings"
              className="flex min-h-[48px] min-w-[48px] items-center justify-center rounded-xl border-2 border-[#2E3444] bg-[#090A0D]/85 text-[#F8FAFC] backdrop-blur-sm shrink-0 transition-colors duration-150 hover:border-[#FACC15] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
            >
              <Settings className="h-5 w-5" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* High-contrast viewfinder framing brackets */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-4 rounded-2xl"
        >
          <span className="absolute left-0 top-14 h-7 w-7 rounded-tl-xl border-l-[3px] border-t-[3px] border-[#FACC15]" />
          <span className="absolute right-0 top-14 h-7 w-7 rounded-tr-xl border-r-[3px] border-t-[3px] border-[#FACC15]" />
          <span className="absolute bottom-8 left-0 h-7 w-7 rounded-bl-xl border-b-[3px] border-l-[3px] border-[#FACC15]" />
          <span className="absolute bottom-8 right-0 h-7 w-7 rounded-br-xl border-b-[3px] border-r-[3px] border-[#FACC15]" />
        </div>

        {/* Bottom measured contrast scrim */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 bottom-0 h-20 bg-gradient-to-t from-black/85 via-black/45 to-transparent"
        />

        <div className="absolute bottom-3 left-4 right-4 flex items-center justify-between gap-3">
          <p className="truncate text-sm font-medium text-[#F8FAFC]" role="status">
            {!connected
              ? 'Disconnected · reconnecting'
              : backend.backendMode === 'cloud'
                ? 'Cloud connected'
                : 'Connected to PC'}
          </p>
          <span className="font-[family-name:var(--font-mono)] text-xs font-medium text-[#FACC15] tabular-nums shrink-0">
            {sourceLabel}
          </span>
        </div>

        {/* Tactile shutter flash feedback */}
        {flashActive && (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 bg-white/80 transition-opacity duration-150"
          />
        )}
      </div>

      {/* Natural Thumb Zone: View 1 <-> View 2 Switch + Symmetric [Clear | Snap | Collected Pictures] Row */}
      <div className="flex shrink-0 flex-col items-center gap-3">
        {modeSwitchSlot}

        <div className="grid w-full max-w-sm grid-cols-3 items-center py-0.5">
          {/* Left Slot: Clear Collected Pictures */}
          <div className="flex items-center justify-start">
            <AnimatePresence>
              {collected.length > 0 && (
                <motion.button
                  key="clear-collected-btn"
                  type="button"
                  initial={{ opacity: 0, scale: 0.9 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0, scale: 0.9 }}
                  transition={{ duration: 0.14 }}
                  onClick={handleClearCollection}
                  disabled={isSending}
                  aria-label="Discard collected pictures from the PC"
                  className="flex min-h-[48px] items-center justify-center gap-1.5 rounded-xl border-2 border-[#7F1D1D] bg-[#2A1215] px-3 text-sm font-bold text-[#FCA5A5] whitespace-nowrap transition-colors hover:bg-[#3B181C] disabled:opacity-50 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
                >
                  <Trash2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>Clear</span>
                </motion.button>
              )}
            </AnimatePresence>
          </div>

          {/* Center Slot: Snap Button */}
          <div className="flex items-center justify-center">
            <button
              type="button"
              onClick={handleSnapClick}
              disabled={!canSnap}
              aria-label={
                cameraSource === 'wearable'
                  ? 'Snap is disabled: press the wearable button to take a picture'
                  : 'Snap picture into collection'
              }
              className={`group relative flex h-20 w-20 items-center justify-center rounded-full border-4 bg-[#090A0D] p-1.5 transition-transform duration-150 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-[#FACC15] focus-visible:ring-offset-4 focus-visible:ring-offset-[#090A0D] ${
                canSnap
                  ? 'border-[#FACC15] hover:scale-[1.03] active:scale-[0.95]'
                  : 'cursor-not-allowed border-[#475068] opacity-45'
              }`}
            >
              <span className="flex h-full w-full items-center justify-center rounded-full bg-[#FACC15] text-[#090A0D] transition-colors group-hover:bg-[#FDE047]">
                {isSnapping ? (
                  <Loader2 className="h-8 w-8 animate-spin" aria-hidden="true" />
                ) : (
                  <Camera className="h-8 w-8" aria-hidden="true" />
                )}
              </span>
            </button>
          </div>

          {/* Right Slot: Collected Pictures Element with Corner Count */}
          <div className="flex items-center justify-end pr-1">
            <AnimatePresence>
              {collected.length > 0 && latestCollected && (
                <motion.button
                  key="collected-pictures-btn"
                  type="button"
                  initial={{ opacity: 0, scale: 0.85 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0, scale: 0.85 }}
                  transition={{ duration: 0.15, ease: [0.16, 1, 0.3, 1] }}
                  onClick={handleSendCollectionClick}
                  disabled={isSending}
                  aria-label={`Send ${collected.length} collected ${
                    collected.length === 1 ? 'picture' : 'pictures'
                  } to AI`}
                  className="group relative flex h-16 w-16 items-center justify-center rounded-2xl border-2 border-[#FACC15] bg-[#14171F] transition-transform duration-150 hover:scale-[1.04] active:scale-[0.95] disabled:opacity-60 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] focus-visible:ring-offset-2 focus-visible:ring-offset-[#090A0D]"
                >
                  <div className="relative h-full w-full overflow-hidden rounded-[14px]">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={`data:image/jpeg;base64,${latestCollected.thumbnail}`}
                      alt="Most recent collected picture"
                      className="absolute inset-0 h-full w-full object-cover"
                    />
                    <div
                      aria-hidden="true"
                      className="absolute inset-0 flex items-center justify-center bg-black/35 transition-colors group-hover:bg-black/20"
                    >
                      {isSending ? (
                        <Loader2 className="h-6 w-6 animate-spin text-[#FACC15]" />
                      ) : (
                        <Send className="h-5 w-5 text-white drop-shadow" />
                      )}
                    </div>
                  </div>

                  {/* Corner Number Badge */}
                  <span
                    aria-hidden="true"
                    className="absolute -right-2.5 -top-2.5 flex h-7 min-w-[28px] items-center justify-center rounded-full border-2 border-[#090A0D] bg-[#FACC15] px-1.5 font-[family-name:var(--font-mono)] text-xs font-bold text-[#090A0D] tabular-nums"
                  >
                    {collected.length}
                  </span>
                </motion.button>
              )}
            </AnimatePresence>
          </div>
        </div>

        <p
          role="status"
          aria-live="polite"
          className="text-center text-xs font-medium text-[#CBD5E1] sm:text-sm"
        >
          {hintText}
        </p>
      </div>
    </section>
  );
}
