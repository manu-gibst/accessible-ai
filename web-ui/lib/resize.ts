/** The PC keeps at most this many pixels on a photo's long side (normalize_image in server.py). */
export const MAX_PHOTO_SIDE = 2048;

/** The size that fits within `max` on both sides, keeping the aspect ratio. Never enlarges. */
export function fitWithin(
  width: number,
  height: number,
  max: number = MAX_PHOTO_SIDE
): { width: number; height: number } {
  const scale = Math.min(1, max / Math.max(width, height));
  return {
    width: Math.max(1, Math.round(width * scale)),
    height: Math.max(1, Math.round(height * scale)),
  };
}

/**
 * Shrinks a photo to the size the PC keeps, as JPEG, before it is sent, so a weak phone
 * connection carries less data. Photos already small enough, and images the browser cannot
 * decode, are returned unchanged; the PC still checks and normalizes every image.
 */
export async function resizeForUpload(
  photo: Blob,
  max: number = MAX_PHOTO_SIDE,
  quality = 0.9
): Promise<Blob> {
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(photo, { imageOrientation: 'from-image' });
  } catch {
    return photo;
  }
  try {
    if (Math.max(bitmap.width, bitmap.height) <= max) return photo;
    const size = fitWithin(bitmap.width, bitmap.height, max);
    const canvas = document.createElement('canvas');
    canvas.width = size.width;
    canvas.height = size.height;
    const context = canvas.getContext('2d');
    if (!context) return photo;
    context.drawImage(bitmap, 0, 0, size.width, size.height);
    const resized = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, 'image/jpeg', quality)
    );
    return resized ?? photo;
  } finally {
    bitmap.close();
  }
}
