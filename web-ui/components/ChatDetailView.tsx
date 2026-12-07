'use client';

import { useEffect, useRef, useState } from 'react';
import Image from 'next/image';
import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  ImageIcon,
  Loader2,
  Send,
  Trash2,
} from 'lucide-react';
import type { Backend } from '@/lib/backend';
import type { ChatItem } from '@/lib/types';
import { AnswerBody } from './AnswerBody';
import { UnimplementedBadge } from './UnimplementedBadge';

interface ChatDetailViewProps {
  chat: ChatItem | null;
  backend: Backend;
  onBack: () => void;
  /** True while photos are being sent to the AI and no chat exists for them yet. */
  sending?: boolean;
  /** Why sending or answering failed; shown instead of an empty pane. */
  sendError?: string;
  onDismissError?: () => void;
  onBackToCamera?: () => void;
}

export function ChatDetailView({
  chat,
  backend,
  onBack,
  sending = false,
  sendError = '',
  onDismissError,
  onBackToCamera,
}: ChatDetailViewProps) {
  const [activeImageIndex, setActiveImageIndex] = useState(0);
  const [imageError, setImageError] = useState(false);
  const threadEndRef = useRef<HTMLDivElement>(null);

  const { fetchFullImage, finishPhoto, removePhoto } = backend;
  const chatId = chat?.id;
  const photo = backend.photos.find((item) => item.id === chatId);
  // Reading a finished answer marks the photo Finished on the PC, as the legacy page does on close.
  const needsFinish = photo?.state === 'Processing' && photo.ai_status === 'done';
  const needsFinishRef = useRef(false);
  needsFinishRef.current = needsFinish;

  useEffect(() => {
    threadEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [chat?.messages.length, chat?.processing]);

  // Load the full-size photo (the list only carries a thumbnail).
  const imageIds = (chat?.images ?? []).map((image) => image.id).join(',');
  useEffect(() => {
    if (imageIds) imageIds.split(',').forEach((id) => fetchFullImage(id));
  }, [imageIds, fetchFullImage, backend.connected]);

  useEffect(() => {
    if (!chatId) return;
    return () => {
      if (needsFinishRef.current) finishPhoto(chatId);
    };
  }, [chatId, finishPhoto]);

  if (!chat) {
    if (sendError) {
      return (
        <div
          role="alert"
          className="flex flex-1 flex-col items-center justify-center gap-4 rounded-3xl border-2 border-[#7F1D1D] bg-[#2A1215] p-10 text-center"
        >
          <p className="font-[family-name:var(--font-display)] text-xl font-bold text-[#FCA5A5]">
            The AI could not answer this photo
          </p>
          <p className="max-w-md text-base text-[#F8FAFC]">{sendError}</p>
          <p className="max-w-md text-sm text-[#CBD5E1]">
            Your photo is safe. It is back in the camera collection, so you can send it again.
          </p>
          <div className="flex flex-wrap justify-center gap-3">
            {onBackToCamera && (
              <button
                type="button"
                onClick={() => {
                  onDismissError?.();
                  onBackToCamera();
                }}
                className="min-h-[48px] rounded-xl bg-[#FACC15] px-5 text-base font-bold text-[#090A0D] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-white"
              >
                Back to camera
              </button>
            )}
            {onDismissError && (
              <button
                type="button"
                onClick={onDismissError}
                className="min-h-[48px] rounded-xl border-2 border-[#2E3444] px-5 text-base font-semibold text-[#F8FAFC] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
              >
                Dismiss
              </button>
            )}
          </div>
        </div>
      );
    }
    if (sending) {
      return (
        <div
          role="status"
          aria-live="polite"
          className="flex flex-1 flex-col items-center justify-center gap-3 rounded-3xl border-2 border-[#2E3444] bg-[#14171F] p-10 text-center"
        >
          <Loader2 className="h-8 w-8 animate-spin text-[#FACC15]" aria-hidden="true" />
          <p className="font-[family-name:var(--font-display)] text-xl font-bold text-[#F8FAFC]">
            Sending your photo to the AI...
          </p>
          <p className="max-w-md text-base text-[#CBD5E1]">
            {backend.status && backend.status.phase !== 'idle' && backend.status.message
              ? backend.status.message
              : 'The answer appears here as soon as the PC starts reading the photo.'}
          </p>
        </div>
      );
    }
    return (
      <div className="flex flex-1 flex-col items-center justify-center rounded-3xl border-2 border-[#2E3444] bg-[#14171F] p-10 text-center">
        <p className="font-[family-name:var(--font-display)] text-xl font-bold text-[#F8FAFC]">
          Select a chat to view details
        </p>
        <p className="mt-2 max-w-md text-base text-[#CBD5E1]">
          Choose any photo or text conversation from the list to read the full
          content, inspect the image, and continue the chat.
        </p>
      </div>
    );
  }

  const images = chat.images ?? [];
  const safeIndex = Math.min(activeImageIndex, Math.max(0, images.length - 1));
  const currentImage = images[safeIndex];

  return (
    <article
      aria-labelledby="detail-chat-title"
      className="flex flex-1 flex-col justify-between gap-4 px-4 pb-4 pt-3 sm:px-6 lg:rounded-3xl lg:border-2 lg:border-[#2E3444] lg:bg-[#11141B] lg:p-6"
    >
      {/* Detail Top Bar */}
      <div className="flex items-center justify-between gap-4 border-b border-[#2E3444] pb-4">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={onBack}
            aria-label="Back to all AI chats"
            className="flex min-h-[48px] min-w-[48px] items-center justify-center gap-2 rounded-xl border-2 border-[#2E3444] bg-[#14171F] px-3 text-base font-semibold text-[#F8FAFC] shrink-0 transition-colors hover:border-[#FACC15]/70 hover:bg-[#1C202B] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] lg:hidden"
          >
            <ArrowLeft className="h-5 w-5" aria-hidden="true" />
            <span>Chats</span>
          </button>

          <div className="min-w-0">
            <h1
              id="detail-chat-title"
              className="truncate font-[family-name:var(--font-display)] text-lg font-bold text-[#F8FAFC] sm:text-xl"
            >
              {chat.title}
            </h1>
            <p className="font-[family-name:var(--font-mono)] text-xs text-[#94A3B8] tabular-nums">
              {chat.kind === 'photo'
                ? images.length > 1
                  ? `${images.length} photos`
                  : 'Photo chat'
                : 'Text chat'}{' '}
              · {chat.createdAt}
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => {
            if (window.confirm('Delete this photo and its answer from the PC?')) {
              removePhoto(chat.id);
              onBack();
            }
          }}
          aria-label="Delete this photo and its answer"
          className="flex min-h-[48px] min-w-[48px] items-center justify-center rounded-xl border-2 border-[#7F1D1D] bg-[#2A1215] text-[#FCA5A5] shrink-0 transition-colors hover:bg-[#3B181C] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
        >
          <Trash2 className="h-5 w-5" aria-hidden="true" />
        </button>
      </div>

      {/* Scrollable Full Content + Conversation Thread */}
      <div className="flex flex-1 flex-col gap-5 overflow-y-auto pr-1">
        {/* Multi-Image or Single-Image Gallery Viewer */}
        {chat.kind === 'photo' && currentImage ? (
          <div className="flex flex-col gap-3">
            <div className="relative aspect-[4/3] w-full overflow-hidden rounded-2xl border-2 border-[#2E3444] bg-[#090A0D]">
              {!imageError ? (
                <Image
                  src={currentImage.src}
                  alt={currentImage.alt || chat.title}
                  fill
                  sizes="(max-width: 1024px) 100vw, 640px"
                  referrerPolicy="no-referrer"
                  onError={() => setImageError(true)}
                  className="object-contain"
                />
              ) : (
                <div className="flex h-full w-full flex-col items-center justify-center gap-2 p-6 text-center">
                  <ImageIcon
                    className="h-10 w-10 text-[#94A3B8]"
                    aria-hidden="true"
                  />
                  <p className="text-sm text-[#CBD5E1]">
                    Captured image unavailable
                  </p>
                </div>
              )}
            </div>

            {images.length > 1 && (
              <div className="flex flex-col gap-2">
                <div className="flex items-center justify-between gap-3">
                  <button
                    type="button"
                    onClick={() => {
                      setImageError(false);
                      setActiveImageIndex((prev) =>
                        prev > 0 ? prev - 1 : images.length - 1
                      );
                    }}
                    aria-label="Previous photo"
                    className="flex min-h-[48px] min-w-[48px] items-center justify-center rounded-xl border-2 border-[#2E3444] bg-[#14171F] text-[#F8FAFC] hover:border-[#FACC15] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
                  >
                    <ChevronLeft className="h-5 w-5" aria-hidden="true" />
                  </button>

                  <span className="font-[family-name:var(--font-mono)] text-sm font-medium text-[#CBD5E1] tabular-nums">
                    Photo {safeIndex + 1} of {images.length}
                  </span>

                  <button
                    type="button"
                    onClick={() => {
                      setImageError(false);
                      setActiveImageIndex((prev) =>
                        prev < images.length - 1 ? prev + 1 : 0
                      );
                    }}
                    aria-label="Next photo"
                    className="flex min-h-[48px] min-w-[48px] items-center justify-center rounded-xl border-2 border-[#2E3444] bg-[#14171F] text-[#F8FAFC] hover:border-[#FACC15] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
                  >
                    <ChevronRight className="h-5 w-5" aria-hidden="true" />
                  </button>
                </div>

                <div className="flex items-center gap-2 overflow-x-auto py-1">
                  {images.map((img, idx) => (
                    <button
                      key={img.id}
                      type="button"
                      onClick={() => {
                        setImageError(false);
                        setActiveImageIndex(idx);
                      }}
                      aria-label={`View photo ${idx + 1} of ${images.length}`}
                      className={`relative h-14 w-14 shrink-0 overflow-hidden rounded-xl border-2 transition-transform focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] ${
                        idx === safeIndex
                          ? 'border-[#FACC15]'
                          : 'border-[#2E3444] opacity-75 hover:opacity-100'
                      }`}
                    >
                      <Image
                        src={img.src}
                        alt={img.alt}
                        fill
                        sizes="56px"
                        referrerPolicy="no-referrer"
                        className="object-cover"
                      />
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        ) : null}

        {/* Full Message Thread */}
        <div
          className="flex flex-col gap-4"
          role="log"
          aria-live="polite"
          aria-label="Conversation messages"
        >
          {chat.messages.map((message) => {
            const isAssistant = message.role === 'assistant';
            return (
              <div
                key={message.id}
                className={`rounded-2xl border-2 p-4 sm:p-5 ${
                  isAssistant
                    ? 'border-[#2E3444] bg-[#14171F]'
                    : 'border-[#3F475C] bg-[#1C202B]'
                }`}
              >
                <div className="mb-2 flex items-center justify-between gap-2">
                  <span
                    className={`text-sm font-bold ${
                      isAssistant ? 'text-[#FACC15]' : 'text-[#F8FAFC]'
                    }`}
                  >
                    {isAssistant ? 'AI Assistant' : 'You'}
                  </span>
                  <span className="font-[family-name:var(--font-mono)] text-xs text-[#94A3B8] tabular-nums">
                    {message.timestamp}
                  </span>
                </div>
                {isAssistant ? (
                  <AnswerBody text={message.content} />
                ) : (
                  <p className="whitespace-pre-wrap text-base leading-relaxed text-[#F8FAFC] sm:text-lg">
                    {message.content}
                  </p>
                )}
              </div>
            );
          })}

          {chat.processing && (
            <div className="flex items-center gap-3 rounded-2xl border-2 border-[#2E3444] bg-[#14171F] p-4 text-base text-[#CBD5E1]">
              <Loader2
                className="h-5 w-5 animate-spin text-[#FACC15]"
                aria-hidden="true"
              />
              <span>AI is reading this photo...</span>
            </div>
          )}
          {chat.error && !chat.processing && (
            <p role="alert" className="rounded-2xl border-2 border-[#7F1D1D] bg-[#2A1215] p-4 text-base text-[#FCA5A5]">
              {chat.error}
            </p>
          )}
          {backend.status?.phase === 'ready' && photo?.ai_status === 'done' && (
            <p className="rounded-2xl border-2 border-[#2E3444] bg-[#14171F] p-4 text-sm text-[#CBD5E1]">
              {backend.status.message}
            </p>
          )}
          <div ref={threadEndRef} />
        </div>
      </div>

      {/* UNIMPLEMENTED(follow-up-chat): the backend answers one photo once; it has no
          multi-turn conversation endpoint, so follow-up questions cannot be sent. */}
      <form
        onSubmit={(event) => event.preventDefault()}
        className="flex flex-col gap-2 border-t border-[#2E3444] pt-4"
        noValidate
      >
        <label htmlFor="continue-chat-input" className="flex items-center gap-2 text-sm text-[#94A3B8]">
          Follow-up questions <UnimplementedBadge />
        </label>
        <div className="flex items-stretch gap-3">
          <input
            id="continue-chat-input"
            type="text"
            disabled
            placeholder="Follow-up questions are not available yet"
            className="min-h-[56px] flex-1 rounded-2xl border-2 border-[#2E3444] bg-[#14171F] px-4 text-base text-[#F8FAFC] placeholder:text-[#8E98AD] disabled:opacity-50 sm:text-lg"
          />
          <button
            type="submit"
            disabled
            aria-label="Send follow-up message (unimplemented)"
            className="flex min-h-[56px] min-w-[56px] items-center justify-center gap-2 rounded-2xl bg-[#FACC15] px-5 text-base font-bold text-[#090A0D] whitespace-nowrap shrink-0 opacity-40"
          >
            <Send className="h-5 w-5" aria-hidden="true" />
            <span className="hidden sm:inline">Continue</span>
          </button>
        </div>
      </form>
    </article>
  );
}
