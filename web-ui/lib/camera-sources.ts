import type { CameraSourceOption } from './types';

export const CAMERA_SOURCE_LABELS: Record<CameraSourceOption, string> = {
  wearable: 'Wearable Camera',
  'paired-phone': 'Paired Phone Camera',
  'device-camera': 'This Device Camera',
};

export const CAMERA_SOURCE_OPTIONS: {
  id: CameraSourceOption;
  label: string;
  description: string;
}[] = [
  {
    id: 'wearable',
    label: CAMERA_SOURCE_LABELS.wearable,
    description:
      'Live view from the XIAO wearable. Press its button to save a photo to the PC.',
  },
  {
    id: 'paired-phone',
    label: CAMERA_SOURCE_LABELS['paired-phone'],
    description:
      'Live view from another phone that has the camera link open. Snap captures a full-resolution photo.',
  },
  {
    id: 'device-camera',
    label: CAMERA_SOURCE_LABELS['device-camera'],
    description:
      'Uses the camera on this device. Needs HTTPS or localhost for browser camera access.',
  },
];

const SOURCE_KEY = 'accessible-ai-camera-source';

export function loadCameraSource(): CameraSourceOption {
  try {
    const stored = localStorage.getItem(SOURCE_KEY);
    if (stored === 'phone' || stored === 'paired-phone') return 'paired-phone';
    if (stored === 'device-camera') return 'device-camera';
  } catch {
    // Storage can be blocked.
  }
  return 'wearable';
}

export function saveCameraSource(source: CameraSourceOption): void {
  try {
    // The legacy page stores 'phone' / 'wearable'; keep that value so both pages agree.
    localStorage.setItem(SOURCE_KEY, source === 'paired-phone' ? 'phone' : source);
  } catch {
    // Storage can be blocked.
  }
}
