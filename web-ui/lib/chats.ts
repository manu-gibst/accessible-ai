import type { GalleryPhoto } from './backend';
import type { ChatItem } from './types';

function clock(date: Date): string {
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function dayLabel(date: Date): string {
  const today = new Date();
  const yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);
  if (date.toDateString() === today.toDateString()) return 'Today';
  if (date.toDateString() === yesterday.toDateString()) return 'Yesterday';
  return date.toLocaleDateString([], { month: 'short', day: 'numeric' });
}

function titleFromAnswer(answer: string, fallback: string): string {
  const firstLine = answer
    .split('\n')
    .map((line) => line.replace(/^[#>*\-\s\d.]+/, '').trim())
    .find(Boolean);
  if (!firstLine) return fallback;
  return firstLine.length > 60 ? `${firstLine.slice(0, 57)}...` : firstLine;
}

/** Photos that were sent to AI (everything except Pending) are the chat history. */
export function photosToChats(
  photos: GalleryPhoto[],
  fullImages: Record<string, string>
): ChatItem[] {
  return photos
    .filter((photo) => photo.state !== 'Pending')
    .map((photo) => {
      const created = new Date(photo.created_at);
      const time = clock(created);
      const fallbackTitle = `Photo from ${time}`;
      const processing = photo.ai_status === 'processing';
      const answered = photo.ai_status === 'done' && photo.answer;
      return {
        id: photo.id,
        kind: 'photo' as const,
        title: answered ? titleFromAnswer(photo.answer, fallbackTitle) : fallbackTitle,
        previewText: answered
          ? photo.answer.replace(/\s+/g, ' ').slice(0, 140)
          : processing
            ? 'AI is reading this photo...'
            : photo.error || 'No answer yet.',
        images: [
          {
            id: photo.id,
            src: fullImages[photo.id] ?? `data:image/jpeg;base64,${photo.thumbnail}`,
            alt: `Photo captured at ${time}`,
          },
        ],
        createdAt: `${dayLabel(created)}, ${time}`,
        processing,
        error: photo.error,
        messages: [
          {
            id: `${photo.id}-user`,
            role: 'user' as const,
            content: 'Photo sent for AI analysis.',
            timestamp: time,
          },
          ...(answered
            ? [
                {
                  id: `${photo.id}-assistant`,
                  role: 'assistant' as const,
                  content: photo.answer,
                  timestamp: time,
                },
              ]
            : []),
        ],
      };
    });
}
