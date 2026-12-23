/** Client for the UCP agent's chat and inspection endpoints. */

import type {
  CartReply,
  ChatReply,
  CheckoutDetails,
  CheckoutStatusReply,
  DetectedLocation,
  Health,
  Profile,
  ProfilePatch,
} from './types'
export class AgentError extends Error {}

// ------------------------------------------------------------ login token

const TOKEN_KEY = 'ucp-token'

/**
 * The token from POST /api/login. Kept in sessionStorage: a page reload stays logged
 * in, but closing the tab or browser logs out, so the next person on a shared machine
 * gets the login screen, and the token is not left on disk. A token the server no longer
 * knows gets a 401, which sends the user back to the login screen.
 */
let token: string | null = null
try {
  // Older versions kept the token in localStorage; drop any leftover so it is never sent.
  localStorage.removeItem(TOKEN_KEY)
  token = sessionStorage.getItem(TOKEN_KEY)
} catch {
  // storage blocked (private window etc.): log in each visit
}

function setToken(value: string | null) {
  token = value
  try {
    if (value) sessionStorage.setItem(TOKEN_KEY, value)
    else sessionStorage.removeItem(TOKEN_KEY)
  } catch {
    // ignore
  }
}

export function hasToken(): boolean {
  return token !== null
}

/** Called when the server rejects our token, so the app can show the login screen. */
let onUnauthorized: () => void = () => {}
export function setUnauthorizedHandler(handler: () => void) {
  onUnauthorized = handler
}

/**
 * The reason FastAPI gives for a failed request: a string from our own checks, or a
 * list of field errors when the body doesn't match the schema (e.g. an unknown field).
 */
async function errorDetail(response: Response): Promise<string | null> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    if (typeof body.detail === 'string') return body.detail
    if (Array.isArray(body.detail)) {
      return body.detail
        .map((item: { loc?: unknown[]; msg?: string }) => {
          const field = item.loc?.filter((part) => part !== 'body').join('.')
          return field ? `${field}: ${item.msg}` : item.msg
        })
        .join('; ')
    }
  } catch {
    // not JSON; fall back to the status code
  }
  return null
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const sentToken = token
  const headers: Record<string, string> = {}
  // A FormData body sets its own multipart content type, boundary included.
  if (!(init?.body instanceof FormData)) headers['content-type'] = 'application/json'
  if (sentToken) headers.authorization = `Bearer ${sentToken}`

  let response: Response
  try {
    response = await fetch(path, { ...init, headers })
  } catch {
    throw new AgentError(
      'Cannot reach the UCP agent. Is it running on port 7000?',
    )
  }
  if (response.status === 401 && sentToken) {
    // Our token is unknown to the server (expired, logged out, or the backend
    // restarted). Drop it and go back to the login screen.
    setToken(null)
    onUnauthorized()
  }
  if (!response.ok) {
    const detail = await errorDetail(response)
    throw new AgentError(detail ?? `${path} failed with status ${response.status}`)
  }
  return (await response.json()) as T
}

export const api = {
  /** Exchange username + password for a token, stored for every later request. */
  login: async (username: string, password: string) => {
    const result = await json<{ token: string; username: string }>('/api/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    })
    setToken(result.token)
    return result.username
  },

  /** Create an account (name and email go to its profile), then log in as it. */
  signup: async (details: {
    username: string
    password: string
    first_name?: string
    last_name?: string
    email?: string
  }) => {
    const result = await json<{ token: string; username: string }>('/api/signup', {
      method: 'POST',
      body: JSON.stringify(details),
    })
    setToken(result.token)
    return result.username
  },

  /** Invalidate the token on the server (best effort) and forget it locally. */
  logout: async () => {
    try {
      if (token) await json('/api/logout', { method: 'POST' })
    } catch {
      // already invalid or server down: forgetting it locally is enough
    } finally {
      setToken(null)
    }
  },

  /** Who the stored token belongs to; used on page load to restore the session. */
  me: () => json<{ username: string }>('/api/me'),

  /**
   * A chat turn. Text-only turns are JSON; a turn with an image is multipart, with the
   * JPEG as the `image` file part so the backend reads raw bytes, not base64.
   */
  chat: (message: string, sessionId: string | null, image?: Blob) => {
    if (!image) {
      return json<ChatReply>('/api/chat', {
        method: 'POST',
        body: JSON.stringify({ message, session_id: sessionId }),
      })
    }
    const form = new FormData()
    form.append('message', message)
    if (sessionId) form.append('session_id', sessionId)
    form.append('image', image, 'photo.jpg')
    return json<ChatReply>('/api/chat/image', { method: 'POST', body: form })
  },

  /** The checkout card's delivery details form, saved in one update (and to the profile if asked). */
  checkoutDetails: (sessionId: string, details: CheckoutDetails, saveToProfile = false) =>
    json<ChatReply>('/api/checkout/details', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId, details, save_to_profile: saveToProfile }),
    }),

  /** A cart card's Checkout button: opens the checkout for that store. */
  startCheckout: (sessionId: string, store: string) =>
    json<ChatReply>('/api/checkout/start', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId, store }),
    }),

  /** The cart popup: every store's cart for this session, fresh from the stores. */
  cart: (sessionId: string | null) =>
    json<CartReply>('/api/cart', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId }),
    }),

  /** Change a cart line's quantity from the cart popup; 0 removes it. */
  cartQuantity: (sessionId: string, variantId: string, quantity: number) =>
    json<ChatReply>('/api/cart/quantity', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId, variant_id: variantId, quantity }),
    }),

  /** The checkout card's Cancel checkout button. */
  cancelCheckout: (sessionId: string) =>
    json<ChatReply>('/api/checkout/cancel', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId }),
    }),

  /** Has the shopper paid on the store's checkout page? Polled while they are away. */
  checkoutStatus: (sessionId: string) =>
    json<CheckoutStatusReply>('/api/checkout/status', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId }),
    }),

  /** The checkout card's Place the order button, for a store with no payment page of its own. */
  completeCheckout: (sessionId: string) =>
    json<CheckoutStatusReply>('/api/checkout/complete', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId }),
    }),

  /** The saved buyer profile and market preferences. */
  profile: () => json<Profile>('/api/profile'),

  /** Ask the backend to detect the request IP from its trusted hosting proxy. */
  detectLocation: () => json<DetectedLocation>('/api/auto-detect-location'),

  /** Partial update; returns the whole profile as the server now has it. */
  updateProfile: (patch: ProfilePatch) =>
    json<Profile>('/api/profile', {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),

  health: () => json<Health>('/api/health'),
}
