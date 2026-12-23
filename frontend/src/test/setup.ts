import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  try {
    sessionStorage.clear()
    localStorage.clear()
  } catch {
    // storage unavailable
  }
})

// jsdom has no layout, so scrolling is a no-op.
Element.prototype.scrollTo = function scrollTo() {}
