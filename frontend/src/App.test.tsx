/**
 * The signed-in app end to end, with the backend faked (src/test/mockApi.ts):
 * chat, the cart popup, checkout, the payment hand-off, cancelling, store cards
 * and the account drawer.
 */

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import App from './App'
import { AuthProvider } from './state/AuthContext'
import { ChatProvider } from './state/ChatContext'
import { CART_BLOCK, PROFILE, STATE, cartReply, checkout, reply } from './test/fixtures'
import { AgentError, api } from './test/mockApi'

vi.mock('./lib/api', () => import('./test/mockApi'))

function renderApp() {
  const user = userEvent.setup()
  render(
    <AuthProvider>
      <ChatProvider>
        <App />
      </ChatProvider>
    </AuthProvider>,
  )
  return user
}

async function say(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.type(screen.getByPlaceholderText(/Search products/), `${text}{Enter}`)
}

beforeEach(() => vi.resetAllMocks())

describe('chat and shell', () => {
  it('greets the buyer, sends messages and suggestions, starts a new chat and signs out', async () => {
    const user = renderApp()
    expect(await screen.findByRole('button', { name: 'Profile: Harry Potter' })).toBeInTheDocument()

    await say(user, 'a sofa')
    expect(api.chat).toHaveBeenCalledWith('a sofa', null)
    expect(await screen.findByText('Hello')).toBeInTheDocument()

    await user.click(await screen.findByRole('button', { name: 'Show more' }))
    await waitFor(() => expect(api.chat).toHaveBeenLastCalledWith('Show more', 'sess-1'))

    await user.click(screen.getByRole('button', { name: 'Sectional sofas under $1,500' }))
    await waitFor(() => expect(api.chat).toHaveBeenCalledTimes(3))

    await user.click(screen.getAllByRole('button', { name: /New chat/ })[0])
    expect(screen.queryByText('Hello')).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(api.logout).toHaveBeenCalled()
  })

  it('shows an agent error as a notice', async () => {
    api.chat.mockRejectedValueOnce(new AgentError('The assistant is unavailable'))
    const user = renderApp()
    await say(user, 'hi')
    expect(await screen.findByText('The assistant is unavailable')).toBeInTheDocument()
  })
})

describe('cart popup', () => {
  it('lists the cart, changes quantities, removes and checks out', async () => {
    const user = renderApp()
    await user.click(screen.getByRole('button', { name: 'Open cart, 0 items' }))
    const drawer = await screen.findByRole('dialog', { name: 'Panel' })
    expect(await within(drawer).findByText('Papasan Chair')).toBeInTheDocument()
    expect(within(drawer).getByText('Backorder')).toBeInTheDocument()
    expect(within(drawer).getByText('Subtotal (3 items)')).toBeInTheDocument()

    await user.click(within(drawer).getByRole('button', { name: 'Increase Papasan Chair' }))
    expect(api.cartQuantity).toHaveBeenCalledWith('sess-1', 'v1', 2)
    await user.click(within(drawer).getAllByRole('button', { name: /Remove/ })[1])
    await waitFor(() => expect(api.cartQuantity).toHaveBeenLastCalledWith('sess-1', 'v2', 0))
    await user.click(within(drawer).getByRole('button', { name: 'Decrease Rug' }))
    await waitFor(() => expect(api.cartQuantity).toHaveBeenLastCalledWith('sess-1', 'v2', 1))

    await user.click(within(drawer).getByRole('button', { name: /Secure checkout/ }))
    expect(api.startCheckout).toHaveBeenCalledWith('sess-1', 'pier1')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('shows the open checkout, placed orders and a cart per store', async () => {
    api.cart.mockResolvedValueOnce(
      cartReply({
        blocks: [CART_BLOCK, { ...CART_BLOCK, store: 'Allbirds', store_id: 'allbirds', currency: 'EUR' }],
        checkout: { ...checkout(), store_id: 'furniturecity' },
        orders: [
          {
            store: 'Pier 1', order_id: 'gid://shopify/Order/42', order_url: 'https://pier1.test/o/42', currency: 'USD',
            total: 5000, line_items: checkout().line_items, address: checkout().address, delivery: 'Standard',
          },
        ],
      }),
    )
    const user = renderApp()
    await user.click(screen.getByRole('button', { name: 'Open cart, 0 items' }))
    const drawer = await screen.findByRole('dialog')
    expect(await within(drawer).findByText('Checkout in progress · Furniture City')).toBeInTheDocument()
    expect(within(drawer).getByText('Ready for payment')).toBeInTheDocument()
    expect(within(drawer).getByText('Local Delivery · $249')).toBeInTheDocument()
    expect(within(drawer).getByText('Pier 1 order placed')).toBeInTheDocument()
    expect(within(drawer).getByText('#42')).toBeInTheDocument()
    expect(within(drawer).getByRole('link', { name: /Track order on Pier 1/ })).toHaveAttribute('href', 'https://pier1.test/o/42')
    expect(within(drawer).getByText('See each store')).toBeInTheDocument()
    await user.click(within(drawer).getByRole('button', { name: /Checkout Allbirds/ }))
    expect(api.startCheckout).toHaveBeenCalledWith('sess-1', 'allbirds')
  })

  it('offers to continue an open checkout, and drops it when that store’s cart changes', async () => {
    api.cart.mockResolvedValueOnce(cartReply({ checkout: { ...checkout({ store: 'Pier 1' }), store_id: 'pier1' } }))
    const user = renderApp()
    await user.click(screen.getByRole('button', { name: 'Open cart, 0 items' }))
    const drawer = await screen.findByRole('dialog')
    expect(await within(drawer).findByText('Checkout in progress · Pier 1')).toBeInTheDocument()
    expect(within(drawer).getByRole('button', { name: /Continue checkout/ })).toBeInTheDocument()
    await user.click(within(drawer).getByRole('button', { name: 'Increase Papasan Chair' }))
    await waitFor(() => expect(within(drawer).queryByText('Checkout in progress · Pier 1')).toBeNull())
    expect(within(drawer).getByRole('button', { name: /Secure checkout/ })).toBeInTheDocument()
  })

  it('suggests ideas when empty and reports errors', async () => {
    api.cart.mockResolvedValueOnce({ ...reply([]), checkout: null, orders: [] })
    const user = renderApp()
    await user.click(screen.getByRole('button', { name: 'Open cart, 0 items' }))
    expect(await screen.findByText('Your cart is empty')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Everyday sneakers' }))
    expect(api.chat).toHaveBeenCalledWith('Everyday sneakers', 'sess-1')

    api.cart.mockRejectedValueOnce(new AgentError('Stores are down'))
    await user.click(screen.getByRole('button', { name: 'Open cart, 0 items' }))
    expect(await screen.findByText('Stores are down')).toBeInTheDocument()
    api.cartQuantity.mockRejectedValueOnce(new Error('x'))
  })

  it('opens from the sidebar once something is in the cart', async () => {
    api.chat.mockResolvedValueOnce(reply([CART_BLOCK], { state: { ...STATE, cart_count: 3, cart_subtotal: 29196 } }))
    const user = renderApp()
    await say(user, 'add the chair')
    await user.click(await screen.findByRole('button', { name: /3 items in cart/ }))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Continue shopping' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})

describe('checkout and payment', () => {
  async function openCheckout(user: ReturnType<typeof userEvent.setup>) {
    api.chat.mockResolvedValueOnce(reply([{ type: 'checkout', checkout: checkout() }]))
    await say(user, 'checkout')
    return screen.findByRole('link', { name: /Continue to payment on Furniture City/ })
  }

  it('saves delivery details, picks delivery and shows store messages', async () => {
    const user = renderApp()
    await openCheckout(user)
    expect(screen.getByText('Pay $799').tagName).toBe('STRONG')
    await user.click(screen.getByRole('button', { name: /Local Delivery/ }))
    expect(api.chat).toHaveBeenLastCalledWith('Local Delivery', 'sess-1')

    await user.click(screen.getByRole('checkbox', { name: /Save these details/ }))
    await user.click(screen.getByRole('button', { name: 'Save details' }))
    expect(api.checkoutDetails).toHaveBeenCalledWith('sess-1', expect.objectContaining({ country: 'US' }), true)
  })

  it('waits for the payment, says when it is not confirmed, then confirms the order', async () => {
    const user = renderApp()
    const pay = await openCheckout(user)
    await user.click(pay)
    expect(screen.getByText('Waiting for your payment on Furniture City')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Reopen payment page/ })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /I’ve paid/ }))
    expect(await screen.findByText('Furniture City hasn’t confirmed a payment yet')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Retry payment/ })).toHaveAttribute('href', 'https://store.test/pay')

    api.checkoutStatus.mockResolvedValueOnce({
      ...reply(),
      payment: { status: 'completed', store: 'Furniture City', currency: 'USD', total: 112990,
        order_id: 'gid://shopify/Order/7', order_url: 'https://store.test/o/7' },
    })
    await user.click(screen.getByRole('button', { name: /I’ve paid/ }))
    expect(await screen.findByText('Your Furniture City order is placed')).toBeInTheDocument()
    expect(screen.getByText('7')).toBeInTheDocument()
    expect(screen.getByText('$1,129.90')).toBeInTheDocument()
    expect(screen.queryByText(/Waiting for your payment/)).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Keep shopping' }))
    expect(api.chat).toHaveBeenLastCalledWith('Find something else', 'sess-1')
  })

  it('says when the store cannot be reached, and when the checkout was canceled', async () => {
    const user = renderApp()
    await user.click(await openCheckout(user))
    api.checkoutStatus.mockRejectedValueOnce(new Error('offline'))
    await user.click(screen.getByRole('button', { name: /I’ve paid/ }))
    expect(await screen.findByText('Couldn’t reach Furniture City to check the payment')).toBeInTheDocument()

    api.checkoutStatus.mockResolvedValueOnce({ ...reply(), payment: { status: 'canceled', store: 'Furniture City' } })
    await user.click(screen.getByRole('button', { name: /I’ve paid/ }))
    expect(await screen.findByText('The Furniture City checkout was canceled')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Try checkout again' }))
    expect(api.chat).toHaveBeenLastCalledWith('Checkout Furniture City', 'sess-1')
  })

  it('reports an expired checkout and stops silently when there is none', async () => {
    const user = renderApp()
    await user.click(await openCheckout(user))
    api.checkoutStatus.mockResolvedValueOnce({ ...reply(), payment: { status: 'expired', store: 'Furniture City' } })
    await user.click(screen.getByRole('button', { name: /I’ve paid/ }))
    expect(await screen.findByText('The Furniture City checkout expired')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'View cart' }))
    expect(api.chat).toHaveBeenLastCalledWith("What's in my cart?", 'sess-1')

    await user.click(screen.getByRole('link', { name: /Continue to payment on Furniture City/ }))
    api.checkoutStatus.mockResolvedValueOnce({ ...reply(), payment: { status: 'none' } })
    await user.click(screen.getByRole('button', { name: /I’ve paid/ }))
    await waitFor(() => expect(screen.queryByText(/Waiting for your payment/)).toBeNull())
  })

  it('cancels the checkout from the banner after asking, or keeps it', async () => {
    const user = renderApp()
    await user.click(await openCheckout(user))
    await user.click(screen.getByRole('button', { name: 'Cancel checkout' }))
    expect(screen.getByText('Cancel the Furniture City checkout? No order will be placed.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Keep it' }))
    expect(api.cancelCheckout).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Cancel checkout' }))
    await user.click(screen.getByRole('button', { name: 'Yes, cancel' }))
    expect(api.cancelCheckout).toHaveBeenCalledWith('sess-1')
    expect(await screen.findByText('Cancelled')).toBeInTheDocument()
    expect(screen.queryByText(/Waiting for your payment/)).toBeNull()
  })

  it('can stop watching the payment', async () => {
    const user = renderApp()
    await user.click(await openCheckout(user))
    await user.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByText(/Waiting for your payment/)).toBeNull()
  })
})

describe('store cards', () => {
  it('shops a store, a category, expands categories and falls back to an initial', async () => {
    api.chat.mockResolvedValueOnce(
      reply([
        {
          type: 'stores',
          stores: [
            { id: 'pier1', name: 'Pier 1', url: 'https://pier1.test', logo: '/logos/pier1.jpg', available: true,
              categories: ['home decoration', 'rugs', 'furniture', 'dining room sets', 'outdoor'] },
            { id: 'down', name: 'Down Store', url: 'https://down.test', logo: null, available: false, categories: [] },
          ],
        },
      ]),
    )
    const user = renderApp()
    await say(user, 'Which stores can you shop at?')
    expect(await screen.findByText('1 of 2 available now')).toBeInTheDocument()
    expect(screen.getByText('Unavailable right now')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Shop Down Store/ })).toBeDisabled()

    fireEvent.error(screen.getByAltText('Pier 1 logo'))
    expect(within(screen.getByRole('region', { name: 'Partner stores' })).getByText('P')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '+2 more' }))
    expect(screen.getByRole('button', { name: 'Outdoor' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Show less' }))
    expect(screen.queryByRole('button', { name: 'Outdoor' })).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Rugs' }))
    expect(api.chat).toHaveBeenLastCalledWith('Show me rugs at Pier 1', 'sess-1')
    await user.click(screen.getByRole('button', { name: /Shop Pier 1/ }))
    await waitFor(() => expect(api.chat).toHaveBeenLastCalledWith('Show me popular home decoration at Pier 1', 'sess-1'))
  })
})

describe('account drawer', () => {
  it('edits, discards and saves the profile with the market following the address', async () => {
    const user = renderApp()
    await user.click(await screen.findByRole('button', { name: 'Profile: Harry Potter' }))
    const city = await screen.findByLabelText('City')
    await waitFor(() => expect(city).toHaveValue('Los Angeles'))
    expect(screen.getByText('@harry-p')).toBeInTheDocument()

    await user.clear(city)
    await user.type(city, 'Pasadena')
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Discard' }))
    expect(city).toHaveValue('Los Angeles')

    await user.selectOptions(screen.getByLabelText('Country'), 'IN')
    await user.selectOptions(screen.getByLabelText('Currency'), 'INR')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(api.updateProfile).toHaveBeenCalledWith(
      expect.objectContaining({
        address: expect.objectContaining({ country: 'IN', city: 'Los Angeles' }),
        market: expect.objectContaining({ country: 'IN', preferred_currency: 'INR', postal_code: '90012' }),
      }),
    )
    expect(await screen.findByText(/All changes saved/)).toBeInTheDocument()
  })

  it('shows a load or save problem and keeps an unknown saved value', async () => {
    api.profile.mockResolvedValueOnce(PROFILE) // the header
    api.profile.mockResolvedValueOnce({ ...PROFILE, market: { ...PROFILE.market, language: 'pt-BR' } })
    api.updateProfile.mockRejectedValueOnce(new Error('phone: invalid format'))
    const user = renderApp()
    await user.click(await screen.findByRole('button', { name: 'Profile: Harry Potter' }))
    await waitFor(() => expect(screen.getByLabelText('Language')).toHaveValue('pt-BR'))
    await user.type(screen.getByLabelText('Phone number'), '9')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('phone: invalid format')).toBeInTheDocument()

    api.profile.mockRejectedValueOnce(new Error('Could not reach the database'))
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('button', { name: 'Profile: Harry Potter' }))
    expect(await screen.findByText('Could not reach the database')).toBeInTheDocument()
  })

  it('works with a backend that has no saved address', async () => {
    const { address: _ignored, ...noAddress } = PROFILE
    api.profile.mockResolvedValue(noAddress)
    const user = renderApp()
    await user.click(await screen.findByRole('button', { name: 'Profile: Harry Potter' }))
    await waitFor(() => expect(screen.getByText('Shopping location')).toBeInTheDocument())
    expect(screen.queryByLabelText('Street address')).toBeNull()
    await user.type(screen.getByLabelText('Postal / ZIP code'), '1')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(api.updateProfile.mock.calls[0][0]).not.toHaveProperty('address')
    api.profile.mockResolvedValue(PROFILE)
  })
})

describe('payment polling', () => {
  it('asks the store on a slowing timer only while the tab is visible, and when the tab returns', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(
      <AuthProvider>
        <ChatProvider>
          <App />
        </ChatProvider>
      </AuthProvider>,
    )
    api.chat.mockResolvedValueOnce(reply([{ type: 'checkout', checkout: checkout() }]))
    await say(user, 'checkout')
    await user.click(await screen.findByRole('link', { name: /Continue to payment/ }))
    api.checkoutStatus.mockClear()

    await act(async () => {
      vi.advanceTimersByTime(10_500)
    })
    await waitFor(() => expect(api.checkoutStatus).toHaveBeenCalledTimes(1))

    await act(async () => {
      window.dispatchEvent(new Event('focus'))
    })
    await waitFor(() => expect(api.checkoutStatus).toHaveBeenCalledTimes(2))

    // Hidden tab: the timer fires but does not ask.
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
    await act(async () => {
      vi.advanceTimersByTime(3 * 60_000)
    })
    expect(api.checkoutStatus).toHaveBeenCalledTimes(2)
    visibility.mockReturnValue('visible')
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    await waitFor(() => expect(api.checkoutStatus).toHaveBeenCalledTimes(3))

    // Long after: the timer stops asking at all.
    await act(async () => {
      vi.advanceTimersByTime(25 * 60_000)
    })
    const calls = api.checkoutStatus.mock.calls.length
    await act(async () => {
      vi.advanceTimersByTime(5 * 60_000)
    })
    expect(api.checkoutStatus.mock.calls.length).toBe(calls)
    visibility.mockRestore()
  })
})
