export type AppView = 'camera' | 'text' | 'chats' | 'settings';

export type ChatKind = 'photo' | 'text';

export interface ChatImage {
  id: string;
  src: string;
  alt: string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp: string;
}

/** One conversation. Today every chat is one gallery photo and its single AI answer. */
export interface ChatItem {
  id: string;
  kind: ChatKind;
  title: string;
  previewText: string;
  images?: ChatImage[];
  createdAt: string;
  messages: ChatMessage[];
  /** AI is still working on this photo. */
  processing: boolean;
  /** Last failure reported by the server, if any. */
  error: string;
}

/** wearable = XIAO ESP32 camera, paired-phone = phone-camera.html, device-camera = this browser. */
export type CameraSourceOption =
  | 'wearable'
  | 'paired-phone'
  | 'device-camera';

export interface KnowledgeDocument {
  id: string;
  name: string;
}

export interface AppSettings {
  cameraSource: CameraSourceOption;
}
