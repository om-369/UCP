import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ChatProvider } from '../../state/ChatContext'
import { checkout } from '../../test/fixtures'
import { CheckoutBlock } from './CheckoutBlock'

vi.mock('../../lib/api', () => import('../../test/mockApi'))

function show(overrides: Parameters<typeof checkout>[0]) {
  return render(
    <ChatProvider>
      <CheckoutBlock checkout={checkout(overrides)} />
    </ChatProvider>,
  )
}

describe('CheckoutBlock', () => {
  it('puts each store error next to the field it is about', () => {
    show({
      status: 'incomplete',
      continue_url: null,
      messages: [
        { type: 'error', code: 'invalid_postal_code_for_zone', content: 'Postal code is not delivered to' },
        { type: 'error', path: '$.buyer.phone_number', content: 'Phone is invalid' },
        { type: 'error', path: '$.buyer.email', content: 'Email is missing' },
        { type: 'error', code: 'invalid_first_name', content: 'First name needed' },
        { type: 'error', code: 'invalid_last_name', content: 'Last name needed' },
        { type: 'error', path: '$.fulfillment.address_locality', content: 'City unknown' },
        { type: 'error', code: 'invalid_province', content: 'Region unknown' },
        { type: 'error', code: 'invalid_country', content: 'Country unknown' },
        { type: 'error', code: 'street_missing', content: 'Street needed' },
        { type: 'error', code: 'out_of_stock', content: 'Sold out' },
      ],
    })
    expect(screen.getByText('Details needed')).toBeInTheDocument()
    for (const text of ['Postal code is not delivered to', 'Phone is invalid', 'Email is missing', 'First name needed',
      'Last name needed', 'City unknown', 'Region unknown', 'Country unknown', 'Street needed']) {
      expect(screen.getByText(text).tagName).toBe('EM')
    }
    // Not about a field: stays in the card's message list.
    expect(screen.getByText('Sold out').closest('.message')).not.toBeNull()
    expect(screen.queryByRole('link', { name: /Continue to payment/ })).toBeNull()
  })

  it('explains a step only the shopper can do on the store page, and shows a finished order without the form', () => {
    show({ status: 'requires_escalation', messages: [{ type: 'error', severity: 'requires_buyer_input', content: 'Tick the box' }] })
    expect(screen.getByText(/step only you can complete there/)).toBeInTheDocument()
    expect(screen.queryByText('Tick the box')).toBeNull()

    show({ status: 'completed', continue_url: null, shipping_options: [], links: [], messages: [] })
    expect(screen.getByText('Order placed')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Save details' })).toHaveLength(1)
  })

  it('labels unknown statuses and free delivery', () => {
    show({ status: 'mystery_state', shipping_options: [{ id: 's', title: 'Pickup', amount: 0 }], totals: [{ type: 'fulfillment', amount: 0 }] })
    expect(screen.getAllByText('Mystery State').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Free').length).toBe(2)
  })
})
