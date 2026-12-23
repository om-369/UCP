/** Sample API data shared by the tests. */

import type { CartReply, ChatReply, CheckoutView, Profile } from '../lib/types'

export const STATE = { cart_count: 0, cart_subtotal: 0, checkout_id: null, order_id: null }

export function reply(blocks: ChatReply['blocks'] = [], extra: Partial<ChatReply> = {}): ChatReply {
  return { session_id: 'sess-1', blocks, suggestions: ['Show more'], state: STATE, ...extra }
}

export const PROFILE: Profile = {
  id: 1,
  schema_version: 2,
  buyer: { first_name: 'Harry', last_name: 'Potter', email: 'harry@example.com', phone: '+1 213 555 0123' },
  market: { country: 'US', preferred_currency: 'USD', language: 'en', region: 'CA', postal_code: '90012' },
  address: { street_address: '200 N Spring St', city: 'Los Angeles', region: 'CA', postal_code: '90012', country: 'US' },
  updated_at: '2026-11-27T10:00:00Z',
}

export const CART_BLOCK = {
  type: 'cart' as const,
  store: 'Pier 1',
  store_id: 'pier1',
  currency: 'USD',
  subtotal: 19196,
  lines: [
    { variant_id: 'v1', title: 'Papasan Chair', variant_label: 'Beige', image: 'https://img.test/c.jpg', price: 19196, quantity: 1, line_total: 19196, availability: 'in_stock' },
    { variant_id: 'v2', title: 'Rug', price: 5000, quantity: 2, line_total: 10000, availability: 'backorder' },
  ],
}

export function checkout(overrides: Partial<CheckoutView> = {}): CheckoutView {
  return {
    id: 'co-1',
    status: 'ready_for_complete',
    currency: 'USD',
    store: 'Furniture City',
    line_items: [{ id: 'l1', title: 'Mattress', variant_label: 'King', image: 'https://img.test/m.jpg', price: 79900, quantity: 1, line_total: 79900 }],
    totals: [
      { type: 'subtotal', amount: 79900 },
      { type: 'fulfillment', amount: 0, display_text: 'Shipping' },
      { type: 'total', amount: 79900 },
    ],
    address: { street_address: '200 N Spring St', address_locality: 'Los Angeles', address_region: 'CA', postal_code: '90012' },
    shipping_options: [{ id: 'ship-1', title: 'Local Delivery', description: 'In 3 days', carrier: 'FC', amount: 24900 }],
    selected_shipping_id: 'ship-1',
    instruments: [],
    messages: [{ type: 'warning', content: '**Pay $799** to complete your purchase.' }],
    links: [{ type: 'privacy_policy', url: 'https://store.test/privacy' }],
    details: {
      email: 'harry@example.com', first_name: 'Harry', last_name: 'Potter', phone: '+1 213 555 0123',
      street_address: '200 N Spring St', city: 'Los Angeles', region: 'CA', postal_code: '90012', country: 'US',
    },
    continue_url: 'https://store.test/pay',
    ...overrides,
  }
}

export function cartReply(extra: Partial<CartReply> = {}): CartReply {
  return { ...reply([CART_BLOCK], { state: { ...STATE, cart_count: 3, cart_subtotal: 29196 } }), checkout: null, orders: [], ...extra }
}
