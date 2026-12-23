/**
 * A fake for src/lib/api.ts: every call is a vi.fn() with a sensible default answer.
 * Use with:  vi.mock('../lib/api', () => import('../test/mockApi'))  (path from the test file)
 */

import { vi } from 'vitest'

import type { CheckoutStatusReply, ProfilePatch } from '../lib/types'
import { PROFILE, cartReply, reply } from './fixtures'

export class AgentError extends Error {}

export const hasToken = vi.fn(() => true)
export const setUnauthorizedHandler = vi.fn()

export const api = {
  login: vi.fn(async (username: string) => username),
  signup: vi.fn(async (details: { username: string }) => details.username),
  logout: vi.fn(async () => {}),
  me: vi.fn(async () => ({ username: 'harry-p' })),
  chat: vi.fn(async () => reply([{ type: 'text', text: 'Hello' }])),
  checkoutDetails: vi.fn(async () => reply()),
  startCheckout: vi.fn(async () => reply()),
  cart: vi.fn(async () => cartReply()),
  cartQuantity: vi.fn(async () => cartReply()),
  cancelCheckout: vi.fn(async () => reply([{ type: 'notice', tone: 'info', text: 'Cancelled' }])),
  checkoutStatus: vi.fn(
    async (_sessionId: string): Promise<CheckoutStatusReply> => ({ ...reply(), payment: { status: 'pending', store: 'Furniture City' } }),
  ),
  profile: vi.fn(async () => PROFILE),
  updateProfile: vi.fn(async (_patch: ProfilePatch) => PROFILE),
  health: vi.fn(async () => ({
    agent: { status: 'ok', version: '1', profile_url: '', merchant_url: '' },
    merchant: { reachable: true, status: 200, latency_ms: 10, name: '4 of 4 stores online' },
    stores: [{ id: 'pier1', name: 'Pier 1', url: 'https://pier1.test', logo: null, category: 'home decoration', online: true }],
  })),
}
