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
    .filter((photo) => photo.state !== 'Pending' && !photo.merged_into)
    .map((photo) => {
      const created = new Date(photo.created_at);
      const time = clock(created);
      const fallbackTitle = photo.photo_ids ? `${photo.photo_ids.length} photos from ${time}` : `Photo from ${time}`;
      const processing = photo.ai_status === 'processing' || Boolean(photo.pending_question);
      const answered = photo.ai_status === 'done' && photo.answer;
      const members = (photo.photo_ids ?? [photo.id])
        .map((id) => photos.find((item) => item.id === id))
        .filter((item): item is GalleryPhoto => Boolean(item));
      return {
        id: photo.id,
        kind: 'photo' as const,
        title: answered ? titleFromAnswer(photo.answer, fallbackTitle) : fallbackTitle,
        previewText: answered
          ? photo.answer.replace(/\s+/g, ' ').slice(0, 140)
          : processing
            ? photo.photo_ids ? 'AI is reading these photos...' : 'AI is reading this photo...'
            : photo.error || 'No answer yet.',
        images: members.map((member, index) => ({
          id: member.id,
          src: fullImages[member.id] ?? `data:image/jpeg;base64,${member.thumbnail}`,
          alt:
            members.length > 1
              ? `Photo ${index + 1} of ${members.length}`
              : `Photo captured at ${time}`,
        })),
        createdAt: `${dayLabel(created)}, ${time}`,
        processing,
        error: photo.error,
        messages: [
          {
            id: `${photo.id}-user`,
            role: 'user' as const,
            content: photo.photo_ids
              ? `${photo.photo_ids.length} photos sent for AI analysis.`
              : 'Photo sent for AI analysis.',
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
          ...(photo.turns ?? []).flatMap((turn, index) => {
            const turnTime = clock(new Date(turn.at));
            return [
              { id: `${photo.id}-q${index}`, role: 'user' as const, content: turn.question, timestamp: turnTime },
              { id: `${photo.id}-a${index}`, role: 'assistant' as const, content: turn.answer, timestamp: turnTime },
            ];
          }),
          ...(photo.pending_question
            ? [{ id: `${photo.id}-pending`, role: 'user' as const, content: photo.pending_question, timestamp: clock(new Date()) }]
            : []),
        ],
      };
    });
}
