'use client';

import { useState } from 'react';
import Image from 'next/image';
import {
  Camera,
  ChevronRight,
  ImageIcon,
  MessageSquareText,
  Settings,
} from 'lucide-react';
import type { ChatItem } from '@/lib/types';

export type ChatFilter = 'all' | 'photo' | 'text';

interface ChatsListViewProps {
  chats: ChatItem[];
  selectedChatId: string | null;
  filter: ChatFilter;
  onFilterChange: (filter: ChatFilter) => void;
  onSelectChat: (chatId: string) => void;
  onStartNewCamera: () => void;
  onStartNewText: () => void;
  onOpenSettings: () => void;
}

function ChatThumbnail({ item }: { item: ChatItem }) {
  const [imgFailed, setImgFailed] = useState(false);
  const leadImage = item.images?.[0];

  if (item.kind === 'text') {
    return (
      <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-xl border border-[#2E3444] bg-[#1C202B] text-[#FACC15]">
        <MessageSquareText className="h-7 w-7" aria-hidden="true" />
      </div>
    );
  }

  if (!leadImage || imgFailed) {
    return (
      <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-xl border border-[#2E3444] bg-[#1C202B] text-[#CBD5E1]">
        <ImageIcon className="h-7 w-7" aria-hidden="true" />
      </div>
    );
  }

  return (
    <div className="relative h-16 w-16 shrink-0 overflow-hidden rounded-xl border border-[#2E3444] bg-[#0B0D12]">
      <Image
        src={leadImage.src}
        alt={leadImage.alt || item.title}
        fill
        sizes="64px"
        referrerPolicy="no-referrer"
        onError={() => setImgFailed(true)}
        className="object-cover"
      />
    </div>
  );
}

export function ChatsListView({
  chats,
  selectedChatId,
  filter,
  onFilterChange,
  onSelectChat,
  onStartNewCamera,
  onStartNewText,
  onOpenSettings,
}: ChatsListViewProps) {
  const filteredChats = chats.filter((item) =>
    filter === 'all' ? true : item.kind === filter
  );

  const counts = {
    all: chats.length,
    photo: chats.filter((c) => c.kind === 'photo').length,
    text: chats.filter((c) => c.kind === 'text').length,
  };

  return (
    <section
      aria-labelledby="chats-heading"
      className="flex flex-1 flex-col gap-4 p-4 sm:p-6 lg:p-0"
    >
      <div className="flex flex-col gap-3">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h1
              id="chats-heading"
              className="font-[family-name:var(--font-display)] text-xl font-bold tracking-[0.01em] text-[#F8FAFC] sm:text-2xl text-balance"
            >
              All AI Chats
            </h1>
            <p className="font-[family-name:var(--font-mono)] text-xs text-[#94A3B8] tabular-nums">
              {filteredChats.length}{' '}
              {filteredChats.length === 1 ? 'conversation' : 'conversations'}
            </p>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onStartNewCamera}
              aria-label="Open camera preview"
              className="flex min-h-[48px] items-center justify-center gap-2 rounded-xl bg-[#FACC15] px-3.5 text-sm font-bold text-[#090A0D] whitespace-nowrap shrink-0 transition-colors hover:bg-[#FDE047] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
            >
              <Camera className="h-5 w-5" aria-hidden="true" />
              <span>Camera</span>
            </button>
            <button
              type="button"
              onClick={onStartNewText}
              aria-label="Open free text input"
              className="flex min-h-[48px] items-center justify-center gap-2 rounded-xl border-2 border-[#2E3444] bg-[#14171F] px-3.5 text-sm font-semibold text-[#F8FAFC] whitespace-nowrap shrink-0 transition-colors hover:border-[#FACC15] hover:bg-[#1C202B] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
            >
              <MessageSquareText className="h-5 w-5" aria-hidden="true" />
              <span className="hidden sm:inline">Text</span>
            </button>
            <button
              type="button"
              onClick={onOpenSettings}
              aria-label="Open settings"
              className="flex min-h-[48px] min-w-[48px] items-center justify-center rounded-xl border-2 border-[#2E3444] bg-[#14171F] text-[#F8FAFC] shrink-0 transition-colors hover:border-[#FACC15] hover:bg-[#1C202B] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
            >
              <Settings className="h-5 w-5" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Interactive Filter Tabs */}
        <div
          role="tablist"
          aria-label="Filter AI chats by type"
          className="grid grid-cols-3 gap-1.5 rounded-2xl border-2 border-[#2E3444] bg-[#14171F] p-1.5"
        >
          {(
            [
              { id: 'all', label: `All (${counts.all})` },
              { id: 'photo', label: `Photos (${counts.photo})` },
              { id: 'text', label: `Texts (${counts.text})` },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={filter === tab.id}
              onClick={() => onFilterChange(tab.id)}
              className={`flex min-h-[48px] items-center justify-center rounded-xl px-3 py-2 text-sm font-semibold whitespace-nowrap shrink-0 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] ${
                filter === tab.id
                  ? 'bg-[#FACC15] text-[#090A0D]'
                  : 'text-[#E2E8F0] hover:bg-[#1C202B] hover:text-white'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {filteredChats.length === 0 ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-4 rounded-2xl border-2 border-[#2E3444] bg-[#14171F] p-8 text-center">
          <p className="text-lg font-semibold text-[#F8FAFC]">
            No {filter === 'all' ? '' : `${filter} `}chats yet
          </p>
          <p className="max-w-sm text-base text-[#CBD5E1]">
            Snap a picture from the camera preview or send a text-only question
            to start a new AI conversation.
          </p>
          <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
            <button
              type="button"
              onClick={onStartNewCamera}
              className="flex min-h-[52px] items-center justify-center gap-2 rounded-xl bg-[#FACC15] px-5 py-3 text-base font-bold text-[#090A0D] whitespace-nowrap transition-transform active:scale-[0.98] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
            >
              <Camera className="h-5 w-5" aria-hidden="true" />
              <span>Open Camera</span>
            </button>
            <button
              type="button"
              onClick={onStartNewText}
              className="flex min-h-[52px] items-center justify-center gap-2 rounded-xl border-2 border-[#2E3444] bg-[#1C202B] px-5 py-3 text-base font-semibold text-[#F8FAFC] whitespace-nowrap transition-colors hover:border-[#FACC15]/70 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
            >
              <MessageSquareText className="h-5 w-5" aria-hidden="true" />
              <span>New Text</span>
            </button>
          </div>
        </div>
      ) : (
        <ul className="flex flex-col gap-3" aria-label="AI chat history">
          {filteredChats.map((item) => {
            const isSelected = selectedChatId === item.id;
            const photoCount = item.images?.length ?? 0;
            const typeLabel =
              item.kind === 'text'
                ? 'Text'
                : photoCount > 1
                  ? `${photoCount} Photos`
                  : 'Photo';

            return (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => onSelectChat(item.id)}
                  aria-current={isSelected ? 'true' : undefined}
                  className={`flex min-h-[92px] w-full items-center gap-4 rounded-2xl border-2 p-4 text-left transition-colors duration-150 active:scale-[0.99] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] ${
                    isSelected
                      ? 'border-[#FACC15] bg-[#1C202B]'
                      : 'border-[#2E3444] bg-[#14171F] hover:border-[#475068] hover:bg-[#191D28]'
                  }`}
                >
                  <ChatThumbnail item={item} />

                  <div className="min-w-0 flex-1">
                    <h2 className="truncate font-[family-name:var(--font-display)] text-base font-bold text-[#F8FAFC] sm:text-lg">
                      {item.title}
                    </h2>
                    <p className="mt-1 line-clamp-2 text-sm leading-snug text-[#CBD5E1] sm:text-base">
                      {item.previewText}
                    </p>
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-[#94A3B8] font-[family-name:var(--font-mono)] tabular-nums">
                      <span>{typeLabel}</span>
                      <span aria-hidden="true">·</span>
                      <span>{item.createdAt}</span>
                      <span aria-hidden="true">·</span>
                      <span>
                        {item.messages.length}{' '}
                        {item.messages.length === 1 ? 'message' : 'messages'}
                      </span>
                    </div>
                  </div>

                  <ChevronRight
                    className="h-6 w-6 shrink-0 text-[#CBD5E1]"
                    aria-hidden="true"
                  />
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
