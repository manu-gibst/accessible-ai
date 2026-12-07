'use client';

import { Camera, MessageSquareText } from 'lucide-react';
import type { AppView } from '@/lib/types';

interface ModeSwitchProps {
  activeMode: 'camera' | 'text';
  onSwitch: (mode: Extract<AppView, 'camera' | 'text'>) => void;
}

export function ModeSwitch({ activeMode, onSwitch }: ModeSwitchProps) {
  return (
    <div
      role="tablist"
      aria-label="Switch between Camera Preview and Free Text Input"
      className="grid w-full grid-cols-2 gap-1.5 rounded-2xl border-2 border-[#2E3444] bg-[#14171F] p-1.5"
    >
      <button
        type="button"
        role="tab"
        aria-selected={activeMode === 'camera'}
        onClick={() => onSwitch('camera')}
        className={`flex min-h-[52px] items-center justify-center gap-2.5 rounded-xl px-4 py-3 text-base font-semibold whitespace-nowrap shrink-0 transition-all duration-150 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] focus-visible:ring-offset-2 focus-visible:ring-offset-[#090A0D] active:scale-[0.98] ${
          activeMode === 'camera'
            ? 'bg-[#FACC15] text-[#090A0D]'
            : 'bg-transparent text-[#E2E8F0] hover:bg-[#1C202B] hover:text-white'
        }`}
      >
        <Camera className="h-5 w-5 shrink-0" aria-hidden="true" />
        <span>Camera</span>
      </button>

      <button
        type="button"
        role="tab"
        aria-selected={activeMode === 'text'}
        onClick={() => onSwitch('text')}
        className={`flex min-h-[52px] items-center justify-center gap-2.5 rounded-xl px-4 py-3 text-base font-semibold whitespace-nowrap shrink-0 transition-all duration-150 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] focus-visible:ring-offset-2 focus-visible:ring-offset-[#090A0D] active:scale-[0.98] ${
          activeMode === 'text'
            ? 'bg-[#FACC15] text-[#090A0D]'
            : 'bg-transparent text-[#E2E8F0] hover:bg-[#1C202B] hover:text-white'
        }`}
      >
        <MessageSquareText className="h-5 w-5 shrink-0" aria-hidden="true" />
        <span>Text Input</span>
      </button>
    </div>
  );
}
