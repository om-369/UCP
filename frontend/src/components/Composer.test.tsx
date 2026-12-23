/**
 * The composer's voice input and image search, with the backend faked (src/test/mockApi.ts)
 * and the browser pieces jsdom lacks (speech recognition, object URLs) stubbed.
 */

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ImageTooLargeError } from '../lib/image'
import { MAX_LISTEN_MS } from '../lib/speech'
import { ChatProvider, useChat } from '../state/ChatContext'
import { api } from '../test/mockApi'
import { Composer } from './Composer'
import { MessageList } from './MessageList'

vi.mock('../lib/api', () => import('../test/mockApi'))

// Only readImage is faked (jsdom cannot decode images); the rest of the module is real.
const readImage = vi.fn()
vi.mock('../lib/image', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../lib/image')>()),
  readImage: (file: File) => readImage(file),
}))

/** A stand-in for the browser's SpeechRecognition that the test drives by hand. */
type FakeResult = ArrayLike<{ transcript: string }> & { isFinal: boolean }

class FakeRecognition {
  static last: FakeRecognition | null = null
  static created = 0
  lang = ''
  continuous = false
  interimResults = false
  onresult: ((event: { results: ArrayLike<FakeResult> }) => void) | null = null
  onend: (() => void) | null = null
  onerror: ((event: { error: string }) => void) | null = null
  start = vi.fn()
  stop = vi.fn(() => this.onend?.())

  constructor() {
    FakeRecognition.last = this
    FakeRecognition.created++
  }

  private results(parts: string[], isFinal: boolean): FakeResult[] {
    return parts.map((transcript) => Object.assign([{ transcript }], { isFinal }))
  }

  /** Words still being recognised (may change). */
  say(...parts: string[]) {
    this.onresult?.({ results: this.results(parts, false) })
  }

  /** Words the browser has settled on. */
  sayFinal(...parts: string[]) {
    this.onresult?.({ results: this.results(parts, true) })
  }

  /** The browser ends the session by itself, as Chrome does after silence or about a minute. */
  end() {
    this.onend?.()
  }

  fail(error: string) {
    this.onerror?.({ error })
  }
}

const enableSpeech = () => {
  ;(window as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition = FakeRecognition
}

function NewChatButton() {
  const { newChat } = useChat()
  return (
    <button type="button" onClick={newChat}>
      New chat
    </button>
  )
}

function renderComposer() {
  const user = userEvent.setup()
  render(
    <ChatProvider>
      <MessageList />
      <Composer />
      <NewChatButton />
    </ChatProvider>,
  )
  return user
}

const photo = new File(['raw-bytes'], 'sofa.png', { type: 'image/png' })
const jpeg = new Blob(['jpeg-bytes'], { type: 'image/jpeg' })
const fileInput = () => document.querySelector<HTMLInputElement>('input[type="file"]')!

let urls = 0
const createObjectURL = vi.fn(() => `blob:image-${++urls}`)
const revokeObjectURL = vi.fn()

beforeEach(() => {
  vi.resetAllMocks()
  urls = 0
  createObjectURL.mockImplementation(() => `blob:image-${++urls}`)
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL, revokeObjectURL }))
  readImage.mockResolvedValue(jpeg)
  FakeRecognition.last = null
})

afterEach(() => {
  vi.unstubAllGlobals()
  delete (window as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition
})

describe('voice input', () => {
  it('has no mic button where the browser has no speech recognition', () => {
    renderComposer()
    expect(screen.queryByRole('button', { name: 'Speak your search' })).not.toBeInTheDocument()
  })

  it('fills the message after what was typed, and stops on a second press', async () => {
    ;(window as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition = FakeRecognition
    const user = renderComposer()
    await user.type(screen.getByRole('textbox', { name: 'Message' }), 'red')

    await user.click(screen.getByRole('button', { name: 'Speak your search' }))
    const recognition = FakeRecognition.last!
    expect(recognition.start).toHaveBeenCalled()
    expect(recognition.interimResults).toBe(true)
    expect(screen.getByRole('button', { name: 'Stop voice input' })).toHaveAttribute('aria-pressed', 'true')

    act(() => recognition.say('velvet ', 'sofa'))
    expect(screen.getByRole('textbox', { name: 'Message' })).toHaveValue('red velvet sofa')

    await user.click(screen.getByRole('button', { name: 'Stop voice input' }))
    expect(recognition.stop).toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Speak your search' })).toHaveAttribute('aria-pressed', 'false')
  })

  it('sends what was spoken like a typed message', async () => {
    ;(window as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition = FakeRecognition
    const user = renderComposer()
    await user.click(screen.getByRole('button', { name: 'Speak your search' }))
    act(() => FakeRecognition.last!.say('papasan chairs'))
    await user.click(screen.getByRole('button', { name: 'Send message' }))
    expect(api.chat).toHaveBeenCalledWith('papasan chairs', null)
  })

  it('explains a blocked microphone, and clears it when voice is tried again', async () => {
    enableSpeech()
    const user = renderComposer()
    await user.click(screen.getByRole('button', { name: 'Speak your search' }))
    act(() => FakeRecognition.last!.fail('not-allowed'))
    expect(screen.getByRole('alert')).toHaveTextContent('Microphone access is blocked.')
    expect(screen.getByRole('button', { name: 'Speak your search' })).toHaveAttribute('aria-pressed', 'false')

    await user.click(screen.getByRole('button', { name: 'Speak your search' }))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('says nothing when the shopper simply did not speak', async () => {
    enableSpeech()
    const user = renderComposer()
    await user.click(screen.getByRole('button', { name: 'Speak your search' }))
    act(() => FakeRecognition.last!.fail('no-speech'))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('keeps what was spoken within the message limit', async () => {
    enableSpeech()
    const user = renderComposer()
    await user.click(screen.getByRole('button', { name: 'Speak your search' }))
    act(() => FakeRecognition.last!.say('a'.repeat(2100)))
    expect((screen.getByRole('textbox', { name: 'Message' }) as HTMLTextAreaElement).value).toHaveLength(2000)
  })
})

describe('continuous listening', () => {
  const mic = () => screen.getByRole('button', { name: /Speak your search|Stop voice input/ })
  const box = () => screen.getByRole('textbox', { name: 'Message' })

  it('listens continuously and says so while the mic is on', async () => {
    enableSpeech()
    const user = renderComposer()
    await user.click(mic())
    expect(FakeRecognition.last!.continuous).toBe(true)
    expect(screen.getByRole('status')).toHaveTextContent('Listening… tap the mic again when you’ve finished')

    await user.click(mic())
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('keeps going when the browser ends a session by itself, and keeps what was said', async () => {
    enableSpeech()
    const user = renderComposer()
    await user.click(mic())
    const first = FakeRecognition.last!
    act(() => first.sayFinal('a red velvet sofa'))
    act(() => first.end()) // a pause: Chrome stops on its own

    const second = FakeRecognition.last!
    expect(second).not.toBe(first)
    expect(second.start).toHaveBeenCalled()
    expect(mic()).toHaveAttribute('aria-pressed', 'true')

    act(() => second.say('under five hundred'))
    expect(box()).toHaveValue('a red velvet sofa under five hundred')
    act(() => second.sayFinal('under five hundred dollars'))
    expect(box()).toHaveValue('a red velvet sofa under five hundred dollars')
  })

  it('carries on through silence until the mic is tapped', async () => {
    enableSpeech()
    const user = renderComposer()
    await user.click(mic())
    for (let round = 0; round < 4; round++) {
      const current = FakeRecognition.last!
      act(() => {
        current.fail('no-speech')
        current.end()
      })
    }
    expect(mic()).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    const created = FakeRecognition.created
    await user.click(mic())
    expect(mic()).toHaveAttribute('aria-pressed', 'false')
    expect(FakeRecognition.created).toBe(created) // tapping stops for good: no restart
  })

  it('stops listening when the message is sent', async () => {
    enableSpeech()
    const user = renderComposer()
    await user.click(mic())
    act(() => FakeRecognition.last!.sayFinal('papasan chairs'))
    const created = FakeRecognition.created
    await user.click(screen.getByRole('button', { name: 'Send message' }))
    expect(api.chat).toHaveBeenCalledWith('papasan chairs', null)
    expect(FakeRecognition.created).toBe(created)
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('does not restart after a real failure', async () => {
    enableSpeech()
    const user = renderComposer()
    await user.click(mic())
    const created = FakeRecognition.created
    act(() => {
      FakeRecognition.last!.fail('audio-capture')
      FakeRecognition.last!.end()
    })
    expect(FakeRecognition.created).toBe(created)
    expect(screen.getByRole('alert')).toHaveTextContent('No microphone was found.')
    expect(mic()).toHaveAttribute('aria-pressed', 'false')
  })

  it('gives up instead of looping when the browser keeps ending at once', async () => {
    enableSpeech()
    const user = renderComposer()
    await user.click(mic())
    for (let round = 0; round < 3; round++) {
      const current = FakeRecognition.last!
      act(() => current.end())
    }
    expect(mic()).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('alert')).toHaveTextContent('Voice input stopped unexpectedly.')
  })

  it('stops by itself after the two-minute safety limit', () => {
    vi.useFakeTimers()
    enableSpeech()
    renderComposer()
    fireEvent.click(mic())
    expect(mic()).toHaveAttribute('aria-pressed', 'true')
    act(() => {
      vi.advanceTimersByTime(MAX_LISTEN_MS)
    })
    expect(FakeRecognition.last!.stop).toHaveBeenCalled()
    expect(mic()).toHaveAttribute('aria-pressed', 'false')
  })
})

describe('message limit', () => {
  it('limits the message box to what the backend accepts', () => {
    renderComposer()
    expect(screen.getByRole('textbox', { name: 'Message' })).toHaveAttribute('maxlength', '2000')
  })
})

describe('image search', () => {
  it('previews the picked image, which can be removed before sending', async () => {
    const user = renderComposer()
    await user.upload(fileInput(), photo)
    expect(readImage).toHaveBeenCalledWith(photo)
    expect(await screen.findByRole('img', { name: 'Attached image' })).toHaveAttribute('src', 'blob:image-1')

    await user.click(screen.getByRole('button', { name: 'Remove image' }))
    expect(screen.queryByRole('img', { name: 'Attached image' })).not.toBeInTheDocument()
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:image-1')
    expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled()
  })

  it('sends an image on its own with a default request, and shows it in the message', async () => {
    const user = renderComposer()
    await user.upload(fileInput(), photo)
    await screen.findByRole('img', { name: 'Attached image' })
    await user.click(screen.getByRole('button', { name: 'Send message' }))

    expect(api.chat).toHaveBeenCalledWith('Find products like this image', null, jpeg)
    expect(await screen.findByRole('img', { name: 'Searched image' })).toBeInTheDocument()
    expect(screen.getByText('Find products like this image')).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: 'Attached image' })).not.toBeInTheDocument()
  })

  it('sends typed words with the image', async () => {
    const user = renderComposer()
    await user.upload(fileInput(), photo)
    await screen.findByRole('img', { name: 'Attached image' })
    await user.type(screen.getByRole('textbox', { name: 'Message' }), 'in blue{Enter}')
    expect(api.chat).toHaveBeenCalledWith('in blue', null, jpeg)
  })

  it('explains when an image cannot be read and sends nothing', async () => {
    readImage.mockRejectedValueOnce(new Error('bad file'))
    const user = renderComposer()
    await user.upload(fileInput(), photo)
    expect(await screen.findByRole('alert')).toHaveTextContent("That image couldn't be read. Try a JPEG or PNG.")
    expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled()
  })

  it('says when an image is too large', async () => {
    readImage.mockRejectedValueOnce(new ImageTooLargeError())
    const user = renderComposer()
    await user.upload(fileInput(), photo)
    expect(await screen.findByRole('alert')).toHaveTextContent('That image is too large. Use one under 25 MB.')
  })

  it('clears an old image problem once a good image is picked, and when it is removed', async () => {
    readImage.mockRejectedValueOnce(new Error('bad file'))
    const user = renderComposer()
    await user.upload(fileInput(), photo)
    expect(await screen.findByRole('alert')).toBeInTheDocument()

    await user.upload(fileInput(), photo)
    await screen.findByRole('img', { name: 'Attached image' })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    readImage.mockRejectedValueOnce(new Error('bad file'))
    await user.upload(fileInput(), photo)
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Remove image' }))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('releases the images shown in the chat when a new chat starts', async () => {
    const user = renderComposer()
    await user.upload(fileInput(), photo)
    await screen.findByRole('img', { name: 'Attached image' })
    await user.click(screen.getByRole('button', { name: 'Send message' }))
    const shown = (await screen.findByRole('img', { name: 'Searched image' })).getAttribute('src')!

    await user.click(screen.getByRole('button', { name: 'New chat' }))
    await waitFor(() => expect(revokeObjectURL).toHaveBeenCalledWith(shown))
    expect(screen.queryByRole('img', { name: 'Searched image' })).not.toBeInTheDocument()
  })
})
