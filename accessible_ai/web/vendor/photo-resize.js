// Shrinks a photo to the size the PC keeps (2048 px on the long side) before it is sent.
// Same rule as web-ui/lib/resize.ts: keep the two in step. Small photos and images the
// browser cannot decode are returned unchanged; the PC still checks every image.
window.resizePhotoForUpload = async function (photo, max = 2048, quality = 0.9) {
  let bitmap;
  try {
    bitmap = await createImageBitmap(photo, { imageOrientation: 'from-image' });
  } catch {
    return photo;
  }
  try {
    const longSide = Math.max(bitmap.width, bitmap.height);
    if (longSide <= max) return photo;
    const scale = max / longSide;
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return await new Promise(resolve =>
      canvas.toBlob(blob => resolve(blob || photo), 'image/jpeg', quality));
  } finally {
    bitmap.close();
  }
};
