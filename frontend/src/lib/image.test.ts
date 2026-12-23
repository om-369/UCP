/** The composer's image guard: oversized files are refused before the browser decodes them. */

import { afterEach, describe, expect, it, vi } from 'vitest'

import { ImageTooLargeError, MAX_IMAGE_FILE_MB, readImage } from './image'

function fileOfSize(bytes: number): File {
  const file = new File(['x'], 'photo.jpg', { type: 'image/jpeg' })
  Object.defineProperty(file, 'size', { value: bytes })
  return file
}

afterEach(() => vi.unstubAllGlobals())

describe('readImage', () => {
  it('refuses a file over the limit without decoding it', async () => {
    const decode = vi.fn()
    vi.stubGlobal('createImageBitmap', decode)
    await expect(readImage(fileOfSize(MAX_IMAGE_FILE_MB * 1024 * 1024 + 1))).rejects.toBeInstanceOf(ImageTooLargeError)
    expect(decode).not.toHaveBeenCalled()
  })

  it('decodes a file at the limit', async () => {
    const decode = vi.fn().mockRejectedValue(new Error('jsdom cannot decode'))
    vi.stubGlobal('createImageBitmap', decode)
    await expect(readImage(fileOfSize(MAX_IMAGE_FILE_MB * 1024 * 1024))).rejects.toThrow('jsdom cannot decode')
    expect(decode).toHaveBeenCalled()
  })

  it('tells the shopper the limit', () => {
    expect(new ImageTooLargeError().message).toBe('That image is too large. Use one under 25 MB.')
  })
})
