'use client';

import { useEffect, useMemo, useState } from 'react';
import { MotionConfig, AnimatePresence, motion } from 'motion/react';
import { friendlyError, useBackend } from '@/lib/backend';
import { loadCameraSource, saveCameraSource } from '@/lib/camera-sources';
import { photosToChats } from '@/lib/chats';
import type { AppView, CameraSourceOption } from '@/lib/types';
import { ModeSwitch } from './ModeSwitch';
import { CameraPreviewView } from './CameraPreviewView';
import { FreeInputView } from './FreeInputView';
import { ChatsListView, type ChatFilter } from './ChatsListView';
import { ChatDetailView } from './ChatDetailView';
import { SettingsView } from './SettingsView';

export function AccessibleAiApp() {
  const backend = useBackend();
  const [activeView, setActiveView] = useState<AppView>('camera');
  const [previousView, setPreviousView] =
    useState<Exclude<AppView, 'settings'>>('camera');
  const [cameraSource, setCameraSource] = useState<CameraSourceOption>('wearable');
  const [selectedChatId, setSelectedChatId] = useState<string | null>(null);
  const [mobileDetailOpen, setMobileDetailOpen] = useState(false);
  const [chatFilter, setChatFilter] = useState<ChatFilter>('all');
  const [isSending, setIsSending] = useState(false);
  const [sendError, setSendError] = useState('');

  // Read the saved camera source after hydration (localStorage is not available at build time).
  useEffect(() => setCameraSource(loadCameraSource()), []);

  // Every chat is a gallery photo that was sent to AI; the PC keeps them until removed.
  const chats = useMemo(
    () => photosToChats(backend.photos, backend.fullImages),
    [backend.photos, backend.fullImages]
  );
  const selectedChat = chats.find((item) => item.id === selectedChatId) ?? null;

  const handleSelectCameraSource = (source: CameraSourceOption) => {
    setCameraSource(source);
    saveCameraSource(source);
  };

  const handleOpenSettings = () => {
    if (activeView !== 'settings') {
      setPreviousView(activeView);
    }
    setActiveView('settings');
  };

  const handleSendCollected = (photoIds: string[]) => {
    if (photoIds.length === 0 || isSending) return;
    setIsSending(true);
    // The backend answers one photo at a time, so several photos become several chats.
    // UNIMPLEMENTED(multi-image-chat): grouping them into one conversation with one answer.
    setSendError('');
    void backend
      .sendPhotosToAi(photoIds)
      .then((result) => setSendError(result.error))
      .catch((error) => setSendError(friendlyError(error instanceof Error ? error.message : String(error))))
      .finally(() => setIsSending(false));
    setSelectedChatId(photoIds[0]);
    setActiveView('chats');
    setMobileDetailOpen(true);
  };

  const handleSelectChat = (chatId: string) => {
    setSelectedChatId(chatId);
    setMobileDetailOpen(true);
  };

  const handleNavigate = (view: AppView) => {
    setActiveView(view);
    setMobileDetailOpen(false);
    if (view === 'camera' || view === 'text') setPreviousView(view);
  };

  return (
    <MotionConfig reducedMotion="user">
      <div
        className={`flex w-full flex-col bg-[#090A0D] text-[#F8FAFC] ${
          activeView === 'camera' ? 'h-dvh overflow-hidden' : 'min-h-dvh'
        }`}
      >
        <main className="flex w-full flex-1 flex-col">
          <AnimatePresence mode="wait" initial={false}>
            {activeView === 'camera' && (
              <motion.div
                key="view-camera"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.15, ease: [0.16, 1, 0.3, 1] }}
                className="flex h-dvh flex-col overflow-hidden"
              >
                <CameraPreviewView
                  backend={backend}
                  isSending={isSending}
                  chatCount={chats.length}
                  cameraSource={cameraSource}
                  onOpenChats={() => handleNavigate('chats')}
                  onOpenSettings={handleOpenSettings}
                  onSendCollected={handleSendCollected}
                  modeSwitchSlot={
                    <ModeSwitch
                      activeMode="camera"
                      onSwitch={(mode) => handleNavigate(mode)}
                    />
                  }
                />
              </motion.div>
            )}

            {activeView === 'text' && (
              <motion.div
                key="view-text"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -6 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className="flex flex-1 flex-col"
              >
                <FreeInputView
                  chatCount={chats.length}
                  onOpenChats={() => handleNavigate('chats')}
                  onOpenSettings={handleOpenSettings}
                  modeSwitchSlot={
                    <ModeSwitch
                      activeMode="text"
                      onSwitch={(mode) => handleNavigate(mode)}
                    />
                  }
                />
              </motion.div>
            )}

            {activeView === 'chats' && (
              <motion.div
                key="view-chats"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -6 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className="mx-auto flex w-full max-w-6xl flex-1 flex-col lg:grid lg:grid-cols-12 lg:gap-6 lg:p-6"
              >
                {/* List Column (hidden on mobile only when Detail View is open) */}
                <div
                  className={`flex flex-col lg:col-span-5 ${
                    mobileDetailOpen ? 'hidden lg:flex' : 'flex flex-1'
                  }`}
                >
                  <ChatsListView
                    chats={chats}
                    selectedChatId={selectedChatId}
                    filter={chatFilter}
                    onFilterChange={setChatFilter}
                    onSelectChat={handleSelectChat}
                    onStartNewCamera={() => handleNavigate('camera')}
                    onStartNewText={() => handleNavigate('text')}
                    onOpenSettings={handleOpenSettings}
                  />
                </div>

                {/* Detail Column (full screen on mobile when item clicked, right pane on desktop) */}
                <div
                  className={`flex flex-col lg:col-span-7 ${
                    mobileDetailOpen ? 'flex flex-1' : 'hidden lg:flex'
                  }`}
                >
                  <ChatDetailView
                    key={selectedChat?.id ?? 'empty'}
                    chat={selectedChat}
                    backend={backend}
                    onBack={() => setMobileDetailOpen(false)}
                    sending={isSending}
                    sendError={sendError}
                    onDismissError={() => setSendError('')}
                    onBackToCamera={() => handleNavigate('camera')}
                  />
                </div>
              </motion.div>
            )}

            {activeView === 'settings' && (
              <motion.div
                key="view-settings"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -6 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className="flex flex-1 flex-col"
              >
                <SettingsView
                  backend={backend}
                  cameraSource={cameraSource}
                  onSelectCameraSource={handleSelectCameraSource}
                  onBack={() => handleNavigate(previousView)}
                />
              </motion.div>
            )}
          </AnimatePresence>
        </main>
      </div>
    </MotionConfig>
  );
}
