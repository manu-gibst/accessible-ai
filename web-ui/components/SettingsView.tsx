'use client';

import { useRef, useState } from 'react';
import {
  ArrowLeft,
  Camera,
  Check,
  Cloud,
  Copy,
  FileText,
  FolderUp,
  Loader2,
  Plus,
  Trash2,
} from 'lucide-react';
import { CAMERA_SOURCE_OPTIONS } from '@/lib/camera-sources';
import {
  MAX_WHATSAPP_NUMBERS,
  WHATSAPP_NUMBER_PATTERN,
  type Backend,
} from '@/lib/backend';
import type { CameraSourceOption } from '@/lib/types';

interface SettingsViewProps {
  backend: Backend;
  cameraSource: CameraSourceOption;
  onSelectCameraSource: (source: CameraSourceOption) => void;
  onBack: () => void;
}

const KNOWLEDGE_FILE = /(\.(txt|md|pdf|docx)|(^|\/)knowledge-pack\.json)$/i;

export function SettingsView({
  backend,
  cameraSource,
  onSelectCameraSource,
  onBack,
}: SettingsViewProps) {
  const [phoneInput, setPhoneInput] = useState('');
  const [phoneError, setPhoneError] = useState<string | null>(null);
  const [kbFeedback, setKbFeedback] = useState<string | null>(null);
  const [kbError, setKbError] = useState<string | null>(null);
  const [linkFeedback, setLinkFeedback] = useState('');

  const docInputRef = useRef<HTMLInputElement>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);

  const { whatsapp, knowledge, backendMode, provider } = backend;
  const inCloud = backendMode === 'cloud';
  const kbDisabled = !backend.connected || !knowledge.loaded || backend.knowledgeBusy || inCloud;

  const handleAddWhatsAppNumber = (event: React.FormEvent) => {
    event.preventDefault();
    // The PC stores numbers as +<country code><digits>, with no spaces or punctuation.
    const cleaned = phoneInput
      .normalize('NFKC')
      .replace(/[\s().-]|\p{Cf}/gu, '');

    if (!WHATSAPP_NUMBER_PATTERN.test(cleaned)) {
      setPhoneError('Use + then the country code and digits only, for example +14155550123.');
      return;
    }
    if (whatsapp.numbers.includes(cleaned)) {
      setPhoneError('This WhatsApp number is already in your list.');
      return;
    }
    if (whatsapp.numbers.length >= MAX_WHATSAPP_NUMBERS) {
      setPhoneError(`You can save up to ${MAX_WHATSAPP_NUMBERS} numbers.`);
      return;
    }
    if (!backend.saveWhatsAppNumbers([...whatsapp.numbers, cleaned])) {
      setPhoneError('PC connection unavailable. Try again when it reconnects.');
      return;
    }
    setPhoneError(null);
    setPhoneInput('');
  };

  const handleRemoveWhatsAppNumber = (numberToRemove: string) => {
    backend.saveWhatsAppNumbers(whatsapp.numbers.filter((num) => num !== numberToRemove));
  };

  const handleFilesSelected = async (files: FileList | null) => {
    const supported = Array.from(files ?? []).filter((file) => KNOWLEDGE_FILE.test(file.webkitRelativePath || file.name));
    if (supported.length === 0) {
      setKbFeedback(null);
      setKbError('No supported files selected. Use TXT, Markdown, PDF, or DOCX.');
      return;
    }
    if (
      knowledge.documents.length > 0 &&
      !window.confirm('Uploading replaces the current knowledge base. Continue?')
    ) {
      return;
    }
    setKbError(null);
    try {
      await backend.replaceKnowledge(supported, setKbFeedback);
      setKbFeedback(`Knowledge base replaced with ${supported.length} ${supported.length === 1 ? 'file' : 'files'}.`);
    } catch (error) {
      setKbFeedback(null);
      setKbError(error instanceof Error ? error.message : 'Upload failed.');
    }
  };

  const handleClearKnowledgeBase = async () => {
    setKbError(null);
    try {
      await backend.clearKnowledge();
      setKbFeedback('Knowledge base cleared.');
    } catch (error) {
      setKbError(error instanceof Error ? error.message : 'Could not clear the knowledge base.');
    }
  };

  const handleCopyLink = async () => {
    if (!backend.pairingLink) return;
    try {
      await navigator.clipboard.writeText(backend.pairingLink);
      setLinkFeedback('Link copied. Open it on the camera phone.');
    } catch {
      setLinkFeedback('Could not copy. Select the link in the box and copy it by hand.');
    }
  };

  const handlePair = () => {
    setLinkFeedback('');
    backend.requestPairing();
  };

  return (
    <section
      aria-labelledby="settings-heading"
      className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-6 p-4 pb-10 sm:p-6 lg:py-8"
    >
      {/* Settings Header */}
      <div className="flex items-center justify-between gap-4 border-b border-[#2E3444] pb-4">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onBack}
            aria-label="Go back"
            className="flex min-h-[48px] min-w-[48px] items-center justify-center gap-2 rounded-xl border-2 border-[#2E3444] bg-[#14171F] px-3.5 text-base font-semibold text-[#F8FAFC] whitespace-nowrap shrink-0 transition-colors hover:border-[#FACC15] hover:bg-[#1C202B] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
          >
            <ArrowLeft className="h-5 w-5" aria-hidden="true" />
            <span>Back</span>
          </button>

          <h1
            id="settings-heading"
            className="font-[family-name:var(--font-display)] text-xl font-bold tracking-[0.01em] text-[#F8FAFC] sm:text-2xl"
          >
            Settings
          </h1>
        </div>
        <span
          role="status"
          className="font-[family-name:var(--font-mono)] text-xs text-[#94A3B8]"
        >
          {!backend.connected ? 'Disconnected' : inCloud ? 'Cloud connected' : 'Connected to PC'}
        </span>
      </div>

      {/* Cloud fallback: stays on the cloud until the user returns to the PC */}
      {inCloud && (
        <div className="flex flex-col gap-3 rounded-2xl border-2 border-[#FACC15]/60 bg-[#14171F] p-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-3">
            <Cloud className="mt-0.5 h-6 w-6 shrink-0 text-[#FACC15]" aria-hidden="true" />
            <div>
              <h2 className="font-[family-name:var(--font-display)] text-lg font-bold text-[#F8FAFC]">
                Using the cloud
              </h2>
              <p className="mt-1 text-sm text-[#CBD5E1] sm:text-base">
                The PC was offline. Photos and answers are temporary here, and documents and WhatsApp
                need the PC.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={backend.switchToPc}
            className="flex min-h-[52px] items-center justify-center rounded-xl bg-[#FACC15] px-5 text-base font-bold text-[#090A0D] whitespace-nowrap shrink-0 hover:bg-[#FDE047] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
          >
            Use PC again
          </button>
        </div>
      )}

      {/* Section 1: Camera Source Options */}
      <div className="flex flex-col gap-4 rounded-2xl border-2 border-[#2E3444] bg-[#14171F] p-5">
        <div className="flex items-center gap-2.5">
          <Camera className="h-6 w-6 text-[#FACC15]" aria-hidden="true" />
          <h2 className="font-[family-name:var(--font-display)] text-lg font-bold text-[#F8FAFC]">
            Camera Source
          </h2>
        </div>

        <div
          role="radiogroup"
          aria-label="Camera source options"
          className="flex flex-col gap-3"
        >
          {CAMERA_SOURCE_OPTIONS.map((option) => {
            const isSelected = cameraSource === option.id;
            return (
              <button
                key={option.id}
                type="button"
                role="radio"
                aria-checked={isSelected}
                onClick={() => onSelectCameraSource(option.id)}
                className={`flex min-h-[68px] w-full items-center justify-between gap-4 rounded-xl border-2 p-4 text-left transition-colors focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] ${
                  isSelected
                    ? 'border-[#FACC15] bg-[#1C202B]'
                    : 'border-[#2E3444] bg-[#0F1218] hover:border-[#475068]'
                }`}
              >
                <div className="min-w-0">
                  <p className="text-base font-bold text-[#F8FAFC]">{option.label}</p>
                  <p className="mt-0.5 text-sm text-[#CBD5E1]">{option.description}</p>
                </div>

                <span
                  aria-hidden="true"
                  className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full border-2 ${
                    isSelected
                      ? 'border-[#FACC15] bg-[#FACC15] text-[#090A0D]'
                      : 'border-[#475068] bg-transparent'
                  }`}
                >
                  {isSelected && <Check className="h-5 w-5" />}
                </span>
              </button>
            );
          })}
        </div>

        {cameraSource === 'paired-phone' && (
          <div className="flex flex-col gap-2 rounded-xl border border-[#2E3444] bg-[#0F1218] p-4">
            <p className="text-sm text-[#CBD5E1]">
              Open the pairing link on the camera phone, allow camera access, and leave that page
              open. It needs HTTPS (such as your hosted address) to use the camera.
            </p>
            <p
              role="status"
              className={`text-sm font-semibold ${
                backend.phoneConnected ? 'text-[#22C55E]' : 'text-[#94A3B8]'
              }`}
            >
              {backend.phoneConnected ? 'Other phone connected' : 'Other phone not connected'}
            </p>
            <button
              type="button"
              onClick={handlePair}
              disabled={backend.pairingPending || !backend.connected}
              className="flex min-h-[48px] items-center justify-center gap-2 self-start rounded-xl border-2 border-[#2E3444] bg-[#1C202B] px-4 text-base font-semibold text-[#F8FAFC] hover:border-[#FACC15] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] disabled:opacity-60"
            >
              <Camera className="h-5 w-5 text-[#FACC15]" aria-hidden="true" />
              <span>{backend.pairingPending ? 'Getting link...' : 'Pair a camera phone'}</span>
            </button>
            {backend.pairingLink && (
              <div className="flex flex-col gap-2">
                <label htmlFor="pairing-link" className="text-sm font-semibold text-[#F8FAFC]">
                  Pairing link
                </label>
                <input
                  id="pairing-link"
                  type="text"
                  readOnly
                  value={backend.pairingLink}
                  onFocus={(event) => event.currentTarget.select()}
                  className="min-h-[48px] w-full rounded-xl border-2 border-[#2E3444] bg-[#090A0D] px-3 text-base text-[#F8FAFC] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
                />
                <button
                  type="button"
                  onClick={handleCopyLink}
                  className="flex min-h-[48px] items-center justify-center gap-2 self-start rounded-xl border-2 border-[#2E3444] bg-[#1C202B] px-4 text-base font-semibold text-[#F8FAFC] hover:border-[#FACC15] focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
                >
                  <Copy className="h-5 w-5 text-[#FACC15]" aria-hidden="true" />
                  <span>Copy link</span>
                </button>
                <p className="text-sm text-[#CBD5E1]">
                  Open this link on the camera phone within 10 minutes. It works once.
                </p>
              </div>
            )}
            <p role="status" className="text-sm text-[#22C55E]">
              {linkFeedback}
            </p>
          </div>
        )}
      </div>

      {/* AI provider */}
      <div className="flex flex-col gap-4 rounded-2xl border-2 border-[#2E3444] bg-[#14171F] p-5">
        <div>
          <h2 className="font-[family-name:var(--font-display)] text-lg font-bold text-[#F8FAFC]">
            AI Provider
          </h2>
          <p className="mt-1 text-sm text-[#CBD5E1] sm:text-base">
            Choose which AI answers your next photo. A specific provider is used on its own: if it
            fails you see the error and no other provider steps in. Automatic tries Codex, then
            Claude Code. OpenRouter sends your photos to OpenRouter and on to the model&apos;s maker.
          </p>
        </div>
        <div role="radiogroup" aria-label="AI provider" className="flex flex-col gap-2.5">
          {provider.providers.map((option) => {
            const selected = provider.selected === option.id;
            return (
              <button
                key={option.id}
                type="button"
                role="radio"
                aria-checked={selected}
                disabled={!provider.connected || !option.available}
                onClick={() => backend.selectProvider(option.id)}
                className={`flex min-h-[56px] flex-col items-start justify-center rounded-xl border-2 px-4 py-2 text-left transition-colors disabled:opacity-40 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] ${
                  selected
                    ? 'border-[#FACC15] bg-[#1F1B0B] text-[#F8FAFC]'
                    : 'border-[#2E3444] bg-[#0F1218] text-[#CBD5E1] hover:border-[#4A5368]'
                }`}
              >
                <span className="text-base font-bold">{option.label}</span>
                {!option.available && option.reason && (
                  <span className="text-sm text-[#94A3B8]">{option.reason}</span>
                )}
              </button>
            );
          })}
        </div>
        {provider.message && (
          <p role="status" className="text-sm text-[#FCA5A5]">
            {provider.message}
          </p>
        )}
      </div>

      {/* Section 2: Configurable WhatsApp Numbers */}
      <div className="flex flex-col gap-4 rounded-2xl border-2 border-[#2E3444] bg-[#14171F] p-5">
        <div>
          <h2 className="font-[family-name:var(--font-display)] text-lg font-bold text-[#F8FAFC]">
            WhatsApp Recipients
          </h2>
          <p className="mt-1 text-sm text-[#CBD5E1] sm:text-base">
            When AI finishes a photo, each saved number gets that photo and a private link to its
            answer. Up to {MAX_WHATSAPP_NUMBERS} numbers. The link works while the PC is online.
          </p>
        </div>

        <form
          onSubmit={handleAddWhatsAppNumber}
          className="flex flex-col gap-2"
          noValidate
        >
          <label htmlFor="whatsapp-number-input" className="sr-only">
            Add WhatsApp phone number
          </label>
          <div className="flex w-full items-stretch gap-2.5 sm:gap-3">
            <input
              id="whatsapp-number-input"
              type="tel"
              value={phoneInput}
              disabled={!whatsapp.available}
              onChange={(e) => {
                setPhoneInput(e.target.value);
                if (phoneError) setPhoneError(null);
              }}
              placeholder="+1 555 019 2834"
              className="min-h-[54px] w-full min-w-0 flex-1 rounded-xl border-2 border-[#2E3444] bg-[#0F1218] px-3.5 font-[family-name:var(--font-mono)] text-base text-[#F8FAFC] placeholder:text-[#8E98AD] focus:border-[#FACC15] focus:outline-none focus:ring-3 focus:ring-[#FACC15]/30 disabled:opacity-50 sm:px-4"
            />
            <button
              type="submit"
              disabled={!whatsapp.available}
              className="flex min-h-[54px] items-center justify-center gap-2 rounded-xl bg-[#FACC15] px-4 text-base font-bold text-[#090A0D] whitespace-nowrap shrink-0 transition-colors hover:bg-[#FDE047] disabled:opacity-40 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15] sm:px-5"
            >
              <Plus className="h-5 w-5" aria-hidden="true" />
              <span>Add</span>
            </button>
          </div>
          {phoneError && (
            <p role="alert" className="text-sm font-semibold text-[#FCA5A5]">
              {phoneError}
            </p>
          )}
        </form>

        <p role="status" className="text-sm text-[#94A3B8]">
          {whatsapp.message}
        </p>

        {whatsapp.numbers.length === 0 ? (
          <p className="rounded-xl border border-[#2E3444] bg-[#0F1218] p-4 text-sm text-[#94A3B8]">
            No WhatsApp numbers configured yet.
          </p>
        ) : (
          <ul
            aria-label="Configured WhatsApp numbers"
            className="flex flex-col gap-2.5"
          >
            {whatsapp.numbers.map((number) => (
              <li
                key={number}
                className="flex min-h-[56px] items-center justify-between gap-3 rounded-xl border border-[#2E3444] bg-[#0F1218] px-4 py-2"
              >
                <span className="font-[family-name:var(--font-mono)] text-base font-medium text-[#F8FAFC] tabular-nums">
                  {number}
                </span>
                <button
                  type="button"
                  disabled={!whatsapp.available}
                  onClick={() => handleRemoveWhatsAppNumber(number)}
                  aria-label={`Remove WhatsApp number ${number}`}
                  className="flex min-h-[48px] min-w-[48px] items-center justify-center rounded-xl text-[#FCA5A5] transition-colors hover:bg-[#2A161A] disabled:opacity-40 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
                >
                  <Trash2 className="h-5 w-5" aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* Section 3: Knowledge Base */}
      <div className="flex flex-col gap-4 rounded-2xl border-2 border-[#2E3444] bg-[#14171F] p-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h2 className="font-[family-name:var(--font-display)] text-lg font-bold text-[#F8FAFC]">
              Knowledge Base
            </h2>
            <p className="mt-1 text-sm text-[#CBD5E1] sm:text-base">
              Upload TXT, Markdown, PDF, or DOCX files for AI to reference when answering photos. Lecture slides and
              long documents need a Knowledge Pack built on your computer with your own Claude Code:{' '}
              <a href="/downloads/build-knowledge-pack.zip" className="font-semibold text-[#FACC15] underline">
                download the skill
              </a>
              , unzip it into <code>~/.claude/skills/</code>, run <code>/_build-knowledge-pack &lt;folder&gt;</code>, then
              open this page on that computer and use Upload Folder. Each upload replaces the whole Knowledge Base.
            </p>
          </div>
          <span className="font-[family-name:var(--font-mono)] text-xs text-[#94A3B8] tabular-nums">
            {knowledge.documents.length} {knowledge.documents.length === 1 ? 'file' : 'files'}
            {knowledge.documents.length > 0 ? ` · ${knowledge.excerpts} excerpts` : ''}
            {knowledge.slides > 0 ? ` · ${knowledge.slides} slides` : ''}
            {knowledge.sections > 0 ? ` · ${knowledge.sections} sections` : ''}
          </span>
        </div>

        {inCloud && (
          <p className="text-sm font-semibold text-[#FACC15]">
            Knowledge documents need the PC connection.
          </p>
        )}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <button
            type="button"
            disabled={kbDisabled}
            onClick={() => docInputRef.current?.click()}
            className="flex min-h-[54px] items-center justify-center gap-2.5 rounded-xl bg-[#FACC15] px-4 py-3 text-base font-bold text-[#090A0D] whitespace-nowrap transition-colors hover:bg-[#FDE047] disabled:opacity-40 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
          >
            <FileText className="h-5 w-5" aria-hidden="true" />
            <span>Choose Documents</span>
          </button>

          <button
            type="button"
            disabled={kbDisabled}
            onClick={() => folderInputRef.current?.click()}
            className="flex min-h-[54px] items-center justify-center gap-2.5 rounded-xl border-2 border-[#2E3444] bg-[#1C202B] px-4 py-3 text-base font-semibold text-[#F8FAFC] whitespace-nowrap transition-colors hover:border-[#FACC15] disabled:opacity-40 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
          >
            <FolderUp className="h-5 w-5 text-[#FACC15]" aria-hidden="true" />
            <span>Upload Folder</span>
          </button>

          <input
            ref={docInputRef}
            type="file"
            multiple
            accept=".txt,.md,.pdf,.docx"
            onChange={(e) => {
              void handleFilesSelected(e.target.files);
              e.target.value = '';
            }}
            className="sr-only"
            aria-label="Choose knowledge base documents"
          />

          <input
            ref={(el) => {
              folderInputRef.current = el;
              if (el) {
                el.setAttribute('webkitdirectory', '');
                el.setAttribute('directory', '');
              }
            }}
            type="file"
            multiple
            onChange={(e) => {
              void handleFilesSelected(e.target.files);
              e.target.value = '';
            }}
            className="sr-only"
            aria-label="Upload knowledge base folder"
          />
        </div>

        {backend.knowledgeBusy && (
          <p className="flex items-center gap-2 text-sm font-medium text-[#FACC15]" role="status">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            {kbFeedback ?? 'Working...'}
          </p>
        )}
        {!backend.knowledgeBusy && kbFeedback && (
          <p className="text-sm font-medium text-[#22C55E]" role="status">
            {kbFeedback}
          </p>
        )}
        {kbError && (
          <p className="text-sm font-semibold text-[#FCA5A5]" role="alert">
            {kbError}
          </p>
        )}

        {knowledge.documents.length === 0 ? (
          <p className="rounded-xl border border-[#2E3444] bg-[#0F1218] p-4 text-sm text-[#94A3B8]">
            {knowledge.loaded ? 'Knowledge base is currently empty.' : 'Checking knowledge base...'}
          </p>
        ) : (
          <ul
            aria-label="Knowledge base documents"
            className="flex max-h-64 flex-col gap-2 overflow-y-auto pr-1"
          >
            {knowledge.documents.map((name) => (
              <li
                key={name}
                className="flex min-h-[56px] items-center rounded-xl border border-[#2E3444] bg-[#0F1218] px-4 py-2"
              >
                <p className="min-w-0 flex-1 truncate text-sm font-semibold text-[#F8FAFC] sm:text-base">
                  {name}
                </p>
              </li>
            ))}
          </ul>
        )}

        <button
          type="button"
          onClick={handleClearKnowledgeBase}
          disabled={kbDisabled || knowledge.documents.length === 0}
          className="flex min-h-[54px] w-full items-center justify-center gap-2 rounded-xl border-2 border-[#7F1D1D] bg-[#2A1215] px-4 py-3 text-base font-bold text-[#FCA5A5] whitespace-nowrap transition-colors hover:bg-[#3B181C] disabled:opacity-40 focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-[#FACC15]"
        >
          <Trash2 className="h-5 w-5" aria-hidden="true" />
          <span>Clear Knowledge Base</span>
        </button>
      </div>
    </section>
  );
}
