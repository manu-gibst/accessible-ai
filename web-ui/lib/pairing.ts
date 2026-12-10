/** Pure helpers for pairing a camera phone and for noticing removed access (see backend.ts). */

export interface PairingState {
  /** Full link to open on the camera phone, or null until one is received. */
  link: string | null;
  /** True after requestPairing() until the server answers. */
  pending: boolean;
}

export interface PairingContext {
  /** Page origin, such as https://manu.wiphk.com. */
  origin: string;
  /** Old-style link used when the server has no accounts (the PC app). */
  legacyLink: string;
}

export const INITIAL_PAIRING: PairingState = { link: null, pending: false };

export const ACCESS_REMOVED_CODE = 1008;

/**
 * Applies a server message to the pairing state. `pairing_link` stores the link; an `error`
 * while a request is pending means the server cannot pair (the PC app), so fall back to the
 * legacy link. Any other message leaves the state unchanged.
 */
export function applyPairingMessage(
  state: PairingState,
  message: { type?: string; path?: string; message?: string },
  context: PairingContext
): PairingState {
  if (message.type === 'pairing_link') {
    const path = message.path;
    if (typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//')) return state;
    return { link: context.origin + path, pending: false };
  }
  if (message.type === 'error' && state.pending) {
    return { link: context.legacyLink, pending: false };
  }
  return state;
}

/** True when the server closed the socket because this device's access was removed. */
export function isAccessRemoved(closeEvent: { code: number }): boolean {
  return closeEvent.code === ACCESS_REMOVED_CODE;
}
