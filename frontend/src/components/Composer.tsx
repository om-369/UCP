/** Suggestion chips, the image chip and the message input with voice and image buttons. */

import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type KeyboardEvent,
} from 'react'

import { ImageTooLargeError, readImage } from '../lib/image'
import { useSpeechInput } from '../lib/speech'
import { useChat } from '../state/ChatContext'
import { IconClose, IconMic, IconPaperclip, IconSend } from './icons'

/** The backend refuses longer messages (client.py MAX_MESSAGE_LENGTH). */
const MAX_MESSAGE_LENGTH = 2000

export function Composer() {
  const { send, sending, suggestions } = useChat()
  const [draft, setDraft] = useState('')
  const [image, setImage] = useState<Blob | null>(null)
  const [attachError, setAttachError] = useState<string | null>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  // What was typed before the mic started, so the transcript is added after it.
  const voiceBase = useRef('')

  // A local preview of the chosen image; released when it is replaced or removed.
  const preview = useMemo(() => (image ? URL.createObjectURL(image) : null), [image])
  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview)
  }, [preview])

  // Speech is added after what was typed, within the same length limit as typing.
  const voice = useSpeechInput((transcript) =>
    setDraft((voiceBase.current + transcript).slice(0, MAX_MESSAGE_LENGTH)),
  )

  const toggleVoice = () => {
    if (voice.listening) {
      voice.stop()
      return
    }
    setAttachError(null)
    voiceBase.current = draft.trim() ? `${draft.trimEnd()} ` : ''
    voice.start()
  }

  const onFileChosen = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    event.target.value = '' // let the same file be picked again later
    if (!file) return
    voice.clearError()
    try {
      setImage(await readImage(file))
      setAttachError(null)
    } catch (err) {
      setAttachError(err instanceof ImageTooLargeError ? err.message : "That image couldn't be read. Try a JPEG or PNG.")
    }
  }

  const removeImage = () => {
    setImage(null)
    setAttachError(null)
  }

  // One message at a time: a problem with the image, or why voice input stopped.
  const problem = attachError ?? voice.error

  // Grow the box with the text instead of scrolling a one-line field.
  useEffect(() => {
    const element = inputRef.current
    if (!element) return
    element.style.height = 'auto'
    element.style.height = `${Math.min(element.scrollHeight, 160)}px`
  }, [draft])

  useEffect(() => {
    if (!sending) inputRef.current?.focus()
  }, [sending])

  const canSend = Boolean(draft.trim() || image)

  const submit = (event?: FormEvent) => {
    event?.preventDefault()
    if (!canSend || sending) return
    if (voice.listening) voice.stop()
    send(draft, image ?? undefined)
    setDraft('')
    setImage(null)
    setAttachError(null)
    voice.clearError()
  }

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      submit()
    }
  }

  return (
    <div className="composer-wrap">
      {suggestions.length > 0 && !sending && (
        <div className="suggestions">
          {suggestions.map((suggestion) => (
            <button
              key={suggestion}
              type="button"
              className="chip"
              onClick={() => send(suggestion)}
            >
              {suggestion}
            </button>
          ))}
        </div>
      )}

      {image && (
        <div className="attach-chip">
          <img src={preview ?? undefined} alt="Attached image" />
          <button type="button" onClick={removeImage} aria-label="Remove image">
            <IconClose size={12} />
          </button>
        </div>
      )}

      {problem && <p className="composer-error" role="alert">{problem}</p>}
      {voice.listening && (
        <p className="composer-listening" role="status">
          Listening… tap the mic again when you’ve finished
        </p>
      )}

      <form className="composer" onSubmit={submit}>
        <textarea
          ref={inputRef}
          rows={1}
          className="composer-input"
          placeholder="Search products or ask a question…"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
          disabled={sending}
          maxLength={MAX_MESSAGE_LENGTH}
          aria-label="Message"
        />
        <button
          type="button"
          className="composer-tool"
          disabled={sending}
          onClick={() => fileInputRef.current?.click()}
          aria-label="Attach image"
        >
          <IconPaperclip size={17} />
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept="image/*"
          hidden
          onChange={onFileChosen}
        />
        {voice.supported && (
          <button
            type="button"
            className={`composer-tool${voice.listening ? ' active' : ''}`}
            disabled={sending}
            onClick={toggleVoice}
            aria-label={voice.listening ? 'Stop voice input' : 'Speak your search'}
            aria-pressed={voice.listening}
          >
            <IconMic size={17} />
          </button>
        )}
        <button
          type="submit"
          className="composer-send"
          disabled={sending || !canSend}
          aria-label="Send message"
        >
          <IconSend size={17} />
        </button>
      </form>

      <p className="composer-hint">
        Product, pricing and availability data come live from each store.
      </p>
    </div>
  )
}
