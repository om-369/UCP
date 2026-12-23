/**
 * Image attachments for the composer. The picked file is downscaled and re-encoded
 * as JPEG in the browser, so a multi-megabyte phone photo becomes a small binary
 * blob before it is uploaded to the backend.
 */

const MAX_SIDE = 1600
const JPEG_QUALITY = 0.85
/** Larger files are refused before decoding: a huge image can freeze or crash the tab. */
export const MAX_IMAGE_FILE_MB = 25

/** The picked file is too large to read; its message is shown to the shopper as it is. */
export class ImageTooLargeError extends Error {
  constructor() {
    super(`That image is too large. Use one under ${MAX_IMAGE_FILE_MB} MB.`)
  }
}

export async function readImage(file: File): Promise<Blob> {
  if (file.size > MAX_IMAGE_FILE_MB * 1024 * 1024) throw new ImageTooLargeError()
  const bitmap = await createImageBitmap(file)
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height))

  const canvas = document.createElement('canvas')
  canvas.width = Math.round(bitmap.width * scale)
  canvas.height = Math.round(bitmap.height * scale)

  const context = canvas.getContext('2d')
  if (!context) throw new Error('Canvas is not available in this browser.')
  // JPEG has no transparency; a white base keeps transparent PNGs from turning black.
  context.fillStyle = '#fff'
  context.fillRect(0, 0, canvas.width, canvas.height)
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
  bitmap.close()

  const blob = await new Promise<Blob | null>((resolve) =>
    canvas.toBlob(resolve, 'image/jpeg', JPEG_QUALITY),
  )
  if (!blob) throw new Error('The image could not be encoded.')
  return blob
}
