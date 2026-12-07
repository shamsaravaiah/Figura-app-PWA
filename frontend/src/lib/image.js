/** Downscale a user photo in the browser before upload (keeps uploads fast on mobile data). */
export async function readAndDownscale(file, maxH = 1600) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((res, rej) => {
      const i = new Image();
      i.onload = () => res(i);
      i.onerror = () => rej(new Error('unreadable'));
      i.src = url;
    });
    const scale = Math.min(1, maxH / img.naturalHeight);
    const w = Math.round(img.naturalWidth * scale), h = Math.round(img.naturalHeight * scale);
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    c.getContext('2d').drawImage(img, 0, 0, w, h);
    const blob = await new Promise(r => c.toBlob(r, 'image/jpeg', 0.86));
    const dataUrl = c.toDataURL('image/jpeg', 0.8);
    return { blob, dataUrl, width: w, height: h, naturalWidth: img.naturalWidth, naturalHeight: img.naturalHeight };
  } finally {
    URL.revokeObjectURL(url);
  }
}
