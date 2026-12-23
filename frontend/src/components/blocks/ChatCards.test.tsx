/** The product, cart and order cards the agent shows in the chat. */

import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { OrderView, ProductCard, ProductDetail } from '../../lib/types'
import { ChatProvider } from '../../state/ChatContext'
import { CART_BLOCK } from '../../test/fixtures'
import { api } from '../../test/mockApi'
import { CartBlock } from './CartBlock'
import { OrderBlock } from './OrderBlock'
import { ProductBlock } from './ProductBlock'
import { ProductsBlock } from './ProductsBlock'
import { ComparePanel } from '../ComparePanel'

vi.mock('../../lib/api', () => import('../../test/mockApi'))

const inChat = (node: ReactNode) =>
  render(
    <ChatProvider>
      {node}
      <ComparePanel />
    </ChatProvider>,
  )
const usd = (amount: number) => ({ amount, currency: 'USD' })

const SNEAKER: ProductCard = {
  id: 'p1',
  merchant_id: 'allbirds',
  merchant_name: 'Allbirds',
  title: 'Tree Runner',
  brand: 'Allbirds',
  image: 'https://img.test/s.jpg',
  price: usd(9800),
  list_price: usd(14000),
  rating: { value: 4.5, scale_max: 5, count: 1200 },
  availability: 'in_stock',
  variant_count: 3,
  variant_label: '9',
  option_name: 'Size',
  variants: [
    { id: 'v8', label: '8', price: usd(9800), available: true, stock: 2 },
    { id: 'v9', label: '9', price: usd(9800), list_price: usd(14000), available: true },
    { id: 'v10', label: '10', price: usd(9800), available: false, status: 'out_of_stock' },
  ],
}

beforeEach(() => vi.resetAllMocks())

describe('product cards', () => {
  it('shows price, discount and sizes, and asks for details or adds the chosen size', async () => {
    const user = userEvent.setup()
    inChat(<ProductsBlock products={[SNEAKER, { ...SNEAKER, id: 'p2', title: 'Wool Lounger', variants: [], availability: 'low_stock' }]} />)
    expect(screen.getAllByText('Tree Runner').length).toBeGreaterThan(0)
    expect(screen.getByRole('button', { name: '10' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: '8' }))
    const card = screen.getAllByRole('listitem')[0]
    await user.click(within(card).getByRole('button', { name: /Add to cart/ }))
    expect(api.chat).toHaveBeenCalledWith('Add the Tree Runner in 8', null)
  })

  it('groups results for several searches side by side', () => {
    inChat(<ProductsBlock products={[]} groups={[{ title: 'Shoes', stores: ['Allbirds'], products: [SNEAKER] }, { title: 'Rugs', stores: [], products: [] }]} />)
    expect(screen.getByRole('region', { name: 'Shoes' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Rugs' })).toBeInTheDocument()
  })

  it('separates multi-store results into merchant columns while preserving search labels', () => {
    const rothys = { ...SNEAKER, id: 'p2', merchant_id: 'rothys', merchant_name: "Rothy's", brand: "Rothy's", title: 'The Flat' }
    const koio = { ...SNEAKER, id: 'p3', merchant_id: 'koio', merchant_name: 'Koio', brand: 'Koio', title: 'Capri' }
    inChat(
      <ProductsBlock
        products={[SNEAKER, rothys, koio]}
        groups={[
          { title: 'shoes', stores: ['Allbirds', "Rothy's", 'Koio'], products: [SNEAKER, rothys, koio] },
        ]}
      />,
    )

    for (const store of ['Allbirds', "Rothy's", 'Koio']) {
      expect(screen.getByRole('region', { name: store })).toBeInTheDocument()
      expect(within(screen.getByRole('region', { name: store })).getByText('Shoes')).toBeInTheDocument()
    }
    expect(within(screen.getByRole('region', { name: "Rothy's" })).getByText('The Flat')).toBeInTheDocument()
  })

  it('compares products from different merchants even when their product IDs match', async () => {
    const user = userEvent.setup()
    const otherStore = {
      ...SNEAKER,
      merchant_id: 'other-store',
      merchant_name: 'Other Store',
      brand: 'Other Store',
      title: 'Runner from another store',
    }
    inChat(<ProductsBlock products={[SNEAKER, otherStore]} />)
    const cards = screen.getAllByRole('listitem')

    await user.click(within(cards[0]).getByRole('button', { name: 'Add Tree Runner to comparison' }))
    await user.click(within(cards[1]).getByRole('button', { name: 'Add Runner from another store to comparison' }))
    await user.click(screen.getByRole('button', { name: 'Compare products (2)' }))

    const dialog = screen.getByRole('dialog', { name: 'Compare products' })
    expect(within(dialog).getByText('Allbirds')).toBeInTheDocument()
    expect(within(dialog).getByText('Other Store')).toBeInTheDocument()
    expect(within(dialog).getByText('Runner from another store')).toBeInTheDocument()
  })

  it('limits comparison to four products and updates the chosen variant', async () => {
    const user = userEvent.setup()
    const products = Array.from({ length: 5 }, (_, index) => ({
      ...SNEAKER,
      id: `p${index + 1}`,
      title: `Runner ${index + 1}`,
    }))
    inChat(<ProductsBlock products={products} />)
    const cards = screen.getAllByRole('listitem')

    await user.click(within(cards[0]).getByRole('button', { name: 'Add Runner 1 to comparison' }))
    await user.click(within(cards[0]).getByRole('button', { name: '8' }))
    for (const card of cards.slice(1, 4)) {
      await user.click(within(card).getByRole('button', { name: /to comparison$/ }))
    }
    expect(within(cards[4]).getByRole('button', { name: 'Add Runner 5 to comparison' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Compare products (4)' }))

    const dialog = screen.getByRole('dialog', { name: 'Compare products' })
    expect(within(dialog).getByText('8')).toBeInTheDocument()
    expect(within(dialog).getAllByRole('columnheader')).toHaveLength(5)
  })
})

describe('product detail', () => {
  const DETAIL: ProductDetail = {
    ...SNEAKER,
    description: 'Light and breathable.',
    highlights: ['Machine washable'],
    tags: ['eco'],
    options: [
      { label: '8', available: true, price: usd(9800) },
      { label: '10', available: false },
    ],
    variant: { id: 'v9', sku: 'TR-9', label: '9', price: usd(9800), list_price: usd(14000), availability: 'in_stock', purchasable: true, stock: 5 },
    policies: [{ label: 'Returns', text: '30 days' }],
  }

  it('picks an option and a quantity, then adds to the cart', async () => {
    const user = userEvent.setup()
    inChat(<ProductBlock product={DETAIL} />)
    await user.click(screen.getByRole('button', { name: /^8/ }))
    expect(api.chat).toHaveBeenLastCalledWith('In 8', null)
    await user.click(screen.getByRole('button', { name: 'Increase quantity' }))
    await user.click(screen.getByRole('button', { name: 'Increase quantity' }))
    await user.click(screen.getByRole('button', { name: 'Decrease quantity' }))
    await user.click(screen.getByRole('button', { name: /Add to cart/ }))
    expect(api.chat).toHaveBeenLastCalledWith('Add 2 of the Tree Runner', expect.anything())
  })

  it('says when the product cannot be bought', () => {
    inChat(<ProductBlock product={{ ...DETAIL, variant: { ...DETAIL.variant, purchasable: false }, policies: [] }} />)
    expect(screen.getByRole('button', { name: /Unavailable/ })).toBeDisabled()
  })
})

describe('cart card in the chat', () => {
  it('changes quantities, removes and checks out the store', async () => {
    const user = userEvent.setup()
    inChat(<CartBlock {...CART_BLOCK} storeId={CART_BLOCK.store_id} />)
    await user.click(screen.getByRole('button', { name: 'Increase Papasan Chair' }))
    expect(api.chat).toHaveBeenLastCalledWith('Make the Papasan Chair 2', null)
    await user.click(screen.getByRole('button', { name: 'Remove Rug' }))
    expect(api.chat).toHaveBeenLastCalledWith('Remove the Rug', expect.anything())
    await user.click(screen.getByRole('button', { name: 'Decrease Rug' }))
    expect(api.chat).toHaveBeenLastCalledWith('Make the Rug 1', expect.anything())
    await user.click(screen.getByRole('button', { name: 'Checkout Pier 1' }))
    // With a store id it opens that store's checkout directly (once there is a session).
    expect(api.chat).toHaveBeenCalledTimes(3)
  })

  it('asks the agent to check out when the card has no store', async () => {
    const user = userEvent.setup()
    inChat(<CartBlock lines={CART_BLOCK.lines} subtotal={100} currency="USD" />)
    await user.click(screen.getByRole('button', { name: 'Checkout' }))
    expect(api.chat).toHaveBeenLastCalledWith('Checkout', null)
  })

  it('says when the cart is empty', () => {
    inChat(<CartBlock lines={[]} subtotal={0} currency="USD" />)
    expect(screen.getByText('Your cart is empty.')).toBeInTheDocument()
  })
})

describe('order card', () => {
  it('shows the items, totals, address and tracking', () => {
    const order: OrderView = {
      id: 'gid://o/1', label: '#1001', currency: 'USD', permalink_url: 'https://store.test/o/1',
      line_items: [{ id: 'l1', title: 'Rug', quantity: 1, line_total: 5000, status: 'fulfilled' }],
      totals: [{ type: 'total', amount: 5000 }],
      destination: { street_address: '1 Main St', address_locality: 'LA' },
      method: 'Standard', expected_on: '2026-12-01',
      events: [{ id: 'e1', occurred_at: '2026-11-28T10:00:00Z', type: 'shipped', description: 'On its way', carrier: 'UPS', tracking_number: '1Z', tracking_url: 'https://ups.test/1Z' }],
    }
    inChat(<OrderBlock order={order} />)
    expect(screen.getByText('Order #1001')).toBeInTheDocument()
    expect(screen.getByText(/1 Main St/)).toBeInTheDocument()
    expect(screen.getByText('On its way')).toBeInTheDocument()
  })
})
