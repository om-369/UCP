/** The real API client against a stubbed fetch: paths, bodies, the token and errors. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

type Call = { url: string; init: RequestInit }

let calls: Call[] = []
let answer: () => Response | Promise<Response>

function ok(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
}

/** A fresh copy of the module, so its token starts from storage again. */
async function load() {
  vi.resetModules()
  return import('./api')
}

beforeEach(() => {
  calls = []
  answer = () => ok({ token: 't-1', username: 'harry' })
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    calls.push({ url, init })
    return answer()
  }))
})

afterEach(() => vi.unstubAllGlobals())

const body = (index = 0) => JSON.parse(String(calls[index].init.body))
const auth = (index = 0) => (calls[index].init.headers as Record<string, string>).authorization

describe('login token', () => {
  it('keeps the token in sessionStorage, sends it, and drops an old localStorage copy', async () => {
    localStorage.setItem('ucp-token', 'stale')
    const { api, hasToken } = await load()
    expect(localStorage.getItem('ucp-token')).toBeNull()
    expect(hasToken()).toBe(false)

    expect(await api.login('harry', 'pw')).toBe('harry')
    expect(calls[0].url).toBe('/api/login')
    expect(body()).toEqual({ username: 'harry', password: 'pw' })
    expect(sessionStorage.getItem('ucp-token')).toBe('t-1')
    expect(hasToken()).toBe(true)

    answer = () => ok({ username: 'harry' })
    await api.me()
    expect(auth(1)).toBe('Bearer t-1')

    answer = () => ok({ status: 'logged out' })
    await api.logout()
    expect(calls[2].url).toBe('/api/logout')
    expect(sessionStorage.getItem('ucp-token')).toBeNull()
    expect(hasToken()).toBe(false)
  })

  it('signs up and is then logged in', async () => {
    const { api, hasToken } = await load()
    await api.signup({ username: 'ada', password: 'long-enough', email: 'ada@example.com' })
    expect(calls[0].url).toBe('/api/signup')
    expect(body()).toEqual({ username: 'ada', password: 'long-enough', email: 'ada@example.com' })
    expect(hasToken()).toBe(true)
  })

  it('accepts the 201 the server answers a new account with', async () => {
    const { api, hasToken } = await load()
    answer = () => ok({ token: 't-new', username: 'ada' }, 201)
    expect(await api.signup({ username: 'ada', password: 'long-enough' })).toBe('ada')
    expect(sessionStorage.getItem('ucp-token')).toBe('t-new')
    expect(hasToken()).toBe(true)
  })

  it('passes on the wait message when sign-in is rate limited, without a token', async () => {
    const { api, hasToken, AgentError } = await load()
    const detail = 'Too many failed sign-in attempts. Try again in 15 minutes.'
    answer = () => ok({ detail }, 429)
    await expect(api.login('harry', 'pw')).rejects.toEqual(new AgentError(detail))
    expect(hasToken()).toBe(false)
  })

  it.each([
    [409, 'That username is already taken'],
    [422, 'email: invalid format'],
    [429, 'Too many sign-ups right now. Try again in 42 minutes.'],
  ])('shows why sign-up failed (%i) and stays logged out', async (status, detail) => {
    const { api, hasToken, AgentError } = await load()
    answer = () => ok({ detail }, status)
    await expect(api.signup({ username: 'ada', password: 'long-enough' })).rejects.toEqual(new AgentError(detail))
    expect(hasToken()).toBe(false)
  })

  it('goes back to the login screen when the server no longer knows the token', async () => {
    sessionStorage.setItem('ucp-token', 'expired')
    const { api, setUnauthorizedHandler, AgentError } = await load()
    const onUnauthorized = vi.fn()
    setUnauthorizedHandler(onUnauthorized)
    answer = () => ok({ detail: 'Log in to continue' }, 401)
    await expect(api.profile()).rejects.toEqual(new AgentError('Log in to continue'))
    expect(onUnauthorized).toHaveBeenCalled()
    expect(sessionStorage.getItem('ucp-token')).toBeNull()
  })

  it('forgets the token locally even when the server cannot be told', async () => {
    sessionStorage.setItem('ucp-token', 't-9')
    const { api, hasToken } = await load()
    answer = () => {
      throw new TypeError('network down')
    }
    await api.logout()
    expect(hasToken()).toBe(false)
  })
})

describe('requests', () => {
  it('uploads a chat turn with an image as multipart form data, token included', async () => {
    sessionStorage.setItem('ucp-token', 't-7')
    const { api } = await load()
    const image = new Blob(['jpeg-bytes'], { type: 'image/jpeg' })
    await api.chat('like this', 's1', image)

    expect(calls[0].url).toBe('/api/chat/image')
    expect(calls[0].init.method).toBe('POST')
    const headers = calls[0].init.headers as Record<string, string>
    // The browser sets the multipart content type with its boundary; a JSON one would break it.
    expect(headers['content-type']).toBeUndefined()
    expect(headers.authorization).toBe('Bearer t-7')
    const form = calls[0].init.body as FormData
    expect(form.get('message')).toBe('like this')
    expect(form.get('session_id')).toBe('s1')
    const file = form.get('image') as File
    expect(file.name).toBe('photo.jpg')
    expect(file.size).toBe(image.size)
  })

  it('leaves the session out of an image turn that starts a new chat', async () => {
    const { api } = await load()
    await api.chat('like this', null, new Blob(['x'], { type: 'image/jpeg' }))
    expect((calls[0].init.body as FormData).has('session_id')).toBe(false)
  })

  it('keeps a text-only chat turn as JSON', async () => {
    const { api } = await load()
    await api.chat('hi', 's1')
    expect(calls[0].url).toBe('/api/chat')
    expect((calls[0].init.headers as Record<string, string>)['content-type']).toBe('application/json')
    expect(body()).toEqual({ message: 'hi', session_id: 's1' })
  })

  it('sends each endpoint its path, method and body', async () => {
    const { api } = await load()
    answer = () => ok({})
    await api.chat('hi', null)
    await api.checkoutDetails('s1', { email: 'a@b.co' } as never, true)
    await api.startCheckout('s1', 'pier1')
    await api.cart(null)
    await api.cartQuantity('s1', 'v1', 0)
    await api.cancelCheckout('s1')
    await api.checkoutStatus('s1')
    await api.updateProfile({ buyer: { first_name: 'H' } })
    await api.health()

    expect(calls.map((c) => `${c.init.method ?? 'GET'} ${c.url}`)).toEqual([
      'POST /api/chat',
      'POST /api/checkout/details',
      'POST /api/checkout/start',
      'POST /api/cart',
      'POST /api/cart/quantity',
      'POST /api/checkout/cancel',
      'POST /api/checkout/status',
      'PATCH /api/profile',
      'GET /api/health',
    ])
    expect(body(0)).toEqual({ message: 'hi', session_id: null })
    expect(body(1)).toEqual({ session_id: 's1', details: { email: 'a@b.co' }, save_to_profile: true })
    expect(body(4)).toEqual({ session_id: 's1', variant_id: 'v1', quantity: 0 })
    expect(body(6)).toEqual({ session_id: 's1' })
  })

  it('turns failures into readable errors', async () => {
    const { api, AgentError } = await load()
    answer = () => ok({ detail: [{ loc: ['body', 'details', 'email'], msg: 'invalid' }, { msg: 'other' }] }, 422)
    await expect(api.chat('x', null)).rejects.toEqual(new AgentError('details.email: invalid; other'))

    answer = () => new Response('<html>oops</html>', { status: 500 })
    await expect(api.health()).rejects.toEqual(new AgentError('/api/health failed with status 500'))

    answer = () => ok({ detail: 'Too many sign-in attempts. Try again in 30 seconds.' }, 429)
    await expect(api.login('a', 'b')).rejects.toEqual(new AgentError('Too many sign-in attempts. Try again in 30 seconds.'))

    answer = () => {
      throw new TypeError('network down')
    }
    await expect(api.me()).rejects.toBeInstanceOf(AgentError)
  })
})
