/** What the composer says when voice input fails, by the Web Speech API's error code. */

import { describe, expect, it } from 'vitest'

import { speechErrorMessage } from './speech'

describe('speechErrorMessage', () => {
  it.each(['no-speech', 'aborted'])('stays quiet for %s, which is not a failure', (code) => {
    expect(speechErrorMessage(code)).toBeNull()
  })

  it.each([
    ['not-allowed', 'Microphone access is blocked.'],
    ['service-not-allowed', 'Microphone access is blocked.'],
    ['audio-capture', 'No microphone was found.'],
    ['network', 'Voice input needs an internet connection.'],
    ['language-not-supported', 'Voice input stopped unexpectedly.'],
  ])('explains %s', (code, start) => {
    expect(speechErrorMessage(code)).toMatch(new RegExp(`^${start.replace('.', '\\.')}`))
  })
})
