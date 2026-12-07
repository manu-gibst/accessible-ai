'use client';

import { useEffect, useRef } from 'react';

declare global {
  interface Window {
    /** Provided by /vendor/answer-renderer.js (Markdown, lists, KaTeX math). */
    renderAnswerInto?: (element: HTMLElement, formatted: string, plain: string) => void;
  }
}

/** Renders an AI answer with the same bundled renderer the rest of the app uses. */
export function AnswerBody({ text }: { text: string }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const render = () => {
      element.style.whiteSpace = window.renderAnswerInto ? 'normal' : 'pre-wrap';
      if (window.renderAnswerInto) window.renderAnswerInto(element, text, text);
      else element.textContent = text;
    };
    render();
    // The renderer script loads after hydration on first visit; render again once it is there.
    if (!window.renderAnswerInto) {
      const timer = setInterval(() => {
        if (window.renderAnswerInto) {
          clearInterval(timer);
          render();
        }
      }, 200);
      return () => clearInterval(timer);
    }
  }, [text]);

  return (
    <div
      ref={ref}
      className="answer-body text-base leading-relaxed text-[#F8FAFC] sm:text-lg"
    />
  );
}
