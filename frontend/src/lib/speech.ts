/**
 * Voice input through the browser's Web Speech API. Chrome, Edge and Safari have it;
 * Firefox does not, so `supported` is false there and the caller hides the button.
 *
 * Listening is continuous: it carries on through pauses until the shopper taps the mic
 * or sends, with MAX_LISTEN_MS as a safety limit. Browsers still end a session on their
 * own now and then (Chrome after about a minute, or after some seconds of silence), so
 * the hook quietly starts a new one and keeps what was already said.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

/** The longest one press of the mic keeps listening, so it is never left on by mistake. */
export const MAX_LISTEN_MS = 2 * 60 * 1000
/** A session that ends this soon with nothing heard counts as a failed start. */
const QUICK_END_MS = 1000
/** That many failed starts in a row: stop retrying instead of looping. */
const MAX_QUICK_ENDS = 3

// Typed locally: the DOM typings don't include the recognition interface everywhere.
type RecognitionResult = ArrayLike<{ transcript: string }> & { isFinal: boolean }
type Recognition = {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((event: { results: ArrayLike<RecognitionResult> }) => void) | null
  onend: (() => void) | null
  onerror: ((event: { error: string }) => void) | null
  start: () => void
  stop: () => void
}

/**
 * What to tell the shopper when recognition fails, by the API's error code. Silence
 * ('no-speech') and a deliberate stop ('aborted') are not failures, so they say nothing
 * and listening simply carries on.
 */
export function speechErrorMessage(code: string): string | null {
  switch (code) {
    case 'no-speech':
    case 'aborted':
      return null
    case 'not-allowed':
    case 'service-not-allowed':
      return 'Microphone access is blocked. Allow it in your browser’s site settings to search by voice.'
    case 'audio-capture':
      return 'No microphone was found. Connect one and try again.'
    case 'network':
      return 'Voice input needs an internet connection. Check it and try again.'
    default:
      return 'Voice input stopped unexpectedly. Try again.'
  }
}

type RecognitionConstructor = new () => Recognition

function recognitionConstructor(): RecognitionConstructor | null {
  const scope = window as Window & {
    SpeechRecognition?: RecognitionConstructor
    webkitSpeechRecognition?: RecognitionConstructor
  }
  return scope.SpeechRecognition ?? scope.webkitSpeechRecognition ?? null
}

const joinText = (...parts: string[]) => parts.map((part) => part.trim()).filter(Boolean).join(' ')

/**
 * `onTranscript` gets everything said since the mic was pressed, across the browser's
 * restarts, with the words still being recognised included, so the caller can show it
 * as it comes in.
 */
export function useSpeechInput(onTranscript: (text: string) => void) {
  const supported = useMemo(() => recognitionConstructor() !== null, [])
  const [listening, setListening] = useState(false)
  /** Why listening stopped on its own, for the composer to show; cleared when it starts again. */
  const [error, setError] = useState<string | null>(null)

  const active = useRef<Recognition | null>(null)
  const callback = useRef(onTranscript)
  /** The shopper wants to be listened to: true from pressing the mic until stopping. */
  const wanted = useRef(false)
  /** Final text from the sessions that already ended since the mic was pressed. */
  const earlier = useRef('')
  /** Final text of the current session so far. */
  const sessionFinal = useRef('')
  const quickEnds = useRef(0)
  const limit = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    callback.current = onTranscript
  }, [onTranscript])

  const finish = useCallback((message: string | null = null) => {
    wanted.current = false
    active.current = null
    if (limit.current) clearTimeout(limit.current)
    limit.current = null
    setListening(false)
    if (message) setError(message)
  }, [])

  // One recognition session. Called on the press, and again whenever the browser ends one.
  // A named function expression, so a session can start the next one by calling itself.
  const begin = useCallback(function beginSession(): void {
    const Recognition = recognitionConstructor()
    if (!Recognition) return finish()

    const recognition = new Recognition()
    const startedAt = Date.now()
    let heard = false
    // 'no-speech' means the browser waited for speech before ending: a normal end, not a failed start.
    let waited = false
    recognition.lang = navigator.language
    recognition.continuous = true
    recognition.interimResults = true

    recognition.onresult = (event) => {
      heard = true
      let final = ''
      let interim = ''
      for (let index = 0; index < event.results.length; index++) {
        const result = event.results[index]
        if (result.isFinal) final += result[0].transcript
        else interim += result[0].transcript
      }
      sessionFinal.current = final
      callback.current(joinText(earlier.current, final, interim))
    }
    recognition.onerror = (event) => {
      if (event.error === 'no-speech') waited = true
      const message = speechErrorMessage(event.error)
      if (message) finish(message) // a real failure; silence just lets the session end and restart
    }
    recognition.onend = () => {
      earlier.current = joinText(earlier.current, sessionFinal.current)
      sessionFinal.current = ''
      if (active.current === recognition) active.current = null
      if (!wanted.current) return finish()

      // The browser ended the session by itself: start another, unless it keeps failing at once.
      const failedStart = !heard && !waited && Date.now() - startedAt < QUICK_END_MS
      quickEnds.current = failedStart ? quickEnds.current + 1 : 0
      if (quickEnds.current >= MAX_QUICK_ENDS) return finish(speechErrorMessage('restart-failed'))
      beginSession()
    }

    try {
      recognition.start()
    } catch {
      // The browser refused to start (for example, another recognition is still running).
      return finish(speechErrorMessage('start-failed'))
    }
    active.current = recognition
  }, [finish])

  const stop = useCallback(() => {
    wanted.current = false
    if (active.current) active.current.stop() // its onend finishes
    else finish()
  }, [finish])

  const start = useCallback(() => {
    if (!recognitionConstructor() || wanted.current) return
    wanted.current = true
    earlier.current = ''
    sessionFinal.current = ''
    quickEnds.current = 0
    setError(null)
    setListening(true)
    limit.current = setTimeout(stop, MAX_LISTEN_MS)
    begin()
  }, [begin, stop])

  // Stop listening if the composer unmounts.
  useEffect(
    () => () => {
      wanted.current = false
      if (limit.current) clearTimeout(limit.current)
      active.current?.stop()
    },
    [],
  )

  const clearError = useCallback(() => setError(null), [])

  return { supported, listening, start, stop, error, clearError }
}
