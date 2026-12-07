'use client';

import { useState } from 'react';
import { History, Send, Settings, Trash2 } from 'lucide-react';
import { UnimplementedBadge } from './UnimplementedBadge';

interface FreeInputViewProps {
  chatCount: number;
  onOpenChats: () => void;
  onOpenSettings: () => void;
  modeSwitchSlot: React.ReactNode;
}

/**
 * UNIMPLEMENTED(text-only-chat): the backend only answers images. There is no text-only prompt
 * message or pipeline path, so this screen is shown but cannot send.
 */
export function FreeInputView({
  chatCount,
  onOpenChats,
  onOpenSettings,
  modeSwitchSlot,
}: FreeInputViewProps) {
  const [prompt, setPrompt] = useState('');

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
  };

  return (
    <section
      aria-labelledby="text-view-heading"
      className="flex min-h-dvh w-full flex-col justify-between gap-4 p-4 sm:p-6 lg:mx-auto lg:max-w-4xl lg:gap-6 lg:py-8"
    >
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1
            id="text-view-heading"
            className="font-[family-name:var(--font-display)] text-xl font-bold tracking-[0.01em] text-[#F8FAFC] sm:text-2xl text-balance"
          >
            Ask Without a Photo <UnimplementedBadge className="align-middle" />
          </h1>
          <p className="mt-1 text-sm text-[#CBD5E1] sm:text-base">
            Text-only questions are not available yet. Use the camera to ask about a photo.
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={onOpenChats}
            aria-label={`Open all AI chats (${chatCount})`}
            className="flex min-h-[48px] items-center justify-center gap-2 rounded-xl border-2 border-[#2E3444] bg-[#14171F] px-3.5 text-sm font-bold text-[#F8FAFC] whitespace-nowrap shrink-0 transition-colors duration-150 hover:border-[#FACC15] hover:bg-[#1C202B] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
          >
            <History className="h-5 w-5 text-[#FACC15]" aria-hidden="true" />
            <span className="tabular-nums">Chats ({chatCount})</span>
          </button>

          <button
            type="button"
            onClick={onOpenSettings}
            aria-label="Open settings"
            className="flex min-h-[48px] min-w-[48px] items-center justify-center rounded-xl border-2 border-[#2E3444] bg-[#14171F] text-[#F8FAFC] shrink-0 transition-colors duration-150 hover:border-[#FACC15] hover:bg-[#1C202B] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
          >
            <Settings className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>
      </div>

      <form
        onSubmit={handleSubmit}
        className="flex flex-1 flex-col justify-between gap-4"
        noValidate
      >
        <div className="flex flex-1 flex-col gap-2">
          <label
            htmlFor="free-input-textarea"
            className="text-base font-semibold text-[#F8FAFC]"
          >
            Your message
          </label>
          <textarea
            id="free-input-textarea"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            disabled
            placeholder="Example: Summarize the steps to set up a daily reminder, or explain a term in plain language..."
            rows={6}
            className="min-h-[200px] flex-1 w-full resize-none rounded-2xl border-2 border-[#2E3444] bg-[#14171F] p-5 text-lg leading-relaxed text-[#F8FAFC] placeholder:text-[#8E98AD] transition-colors focus:border-[#FACC15] focus:outline-none focus:ring-3 focus:ring-[#FACC15]/30"
          />

          <div className="flex items-center justify-between gap-3 pt-1">
            <span className="text-sm text-[#94A3B8]">
              Text-only prompt · No image attached
            </span>
            <span className="font-[family-name:var(--font-mono)] text-xs text-[#94A3B8] tabular-nums shrink-0">
              {prompt.length} chars
            </span>
          </div>
        </div>

        {/* Natural Thumb Zone: View 1 <-> View 2 Switch + Oversized Action Buttons */}
        <div className="flex flex-col gap-4 pt-1">
          {modeSwitchSlot}

          <div className="flex items-center gap-3">
            {prompt.trim().length > 0 && (
              <button
                type="button"
                onClick={() => setPrompt('')}
                aria-label="Clear text input"
                className="flex min-h-[58px] min-w-[58px] items-center justify-center rounded-2xl border-2 border-[#2E3444] bg-[#14171F] px-4 text-[#F8FAFC] transition-colors hover:border-[#F8FAFC]/40 hover:bg-[#1C202B] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
              >
                <Trash2 className="h-6 w-6" aria-hidden="true" />
              </button>
            )}

            <button
              type="submit"
              disabled
              className="flex min-h-[58px] flex-1 items-center justify-center gap-3 rounded-2xl bg-[#FACC15] px-6 py-4 text-lg font-bold text-[#090A0D] whitespace-nowrap transition-transform duration-150 hover:bg-[#FDE047] active:scale-[0.98] disabled:opacity-40 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] focus-visible:ring-offset-2 focus-visible:ring-offset-[#090A0D]"
            >
              <Send className="h-6 w-6" aria-hidden="true" />
              <span>Send to AI (unimplemented)</span>
            </button>
          </div>
        </div>
      </form>
    </section>
  );
}
