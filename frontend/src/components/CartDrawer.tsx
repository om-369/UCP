/**
 * The cart popup, opened from the top bar.
 *
 * It loads every store's cart fresh from the stores (no model call) and changes
 * quantities directly, so it is quick and always shows what the stores hold. Each
 * store checks out separately, so every store gets its own section and button.
 */

import { useCallback, useEffect, useState } from 'react'

import { AgentError, api } from '../lib/api'
import { formatAmount, titleCase } from '../lib/format'
import type { Block, CartLine, CartReply, PlacedOrder } from '../lib/types'
import { useChat } from '../state/ChatContext'
import { Drawer } from './Drawer'
import { IconBag, IconCheck, IconClock, IconExternal, IconLock, IconMapPin, IconMinus, IconPlus, IconShield, IconTrash, IconTruck } from './icons'

type Cart = Extract<Block, { type: 'cart' }>
type Notice = Extract<Block, { type: 'notice' }>

function parse(blocks: Block[]) {
  return {
    carts: blocks.filter((b): b is Cart => b.type === 'cart' && b.lines.length > 0),
    notices: blocks.filter((b): b is Notice => b.type === 'notice'),
  }
}

function Line({
  line,
  currency,
  busy,
  pending,
  onQuantity,
}: {
  line: CartLine
  currency: string
  busy: boolean
  pending: boolean
  onQuantity: (quantity: number) => void
}) {
  return (
    <li className={`cd-line${pending ? ' busy' : ''}`}>
      {line.image ? <img className="cd-thumb" src={line.image} alt="" /> : <div className="cd-thumb" />}
      <div className="cd-line-main">
        <div className="cd-line-title">{line.title}</div>
        <div className="cd-line-meta">
          {line.variant_label && <span>{line.variant_label}</span>}
          <span>{formatAmount(line.price, currency)} each</span>
          {line.availability && line.availability !== 'in_stock' && (
            <span className="badge warning">{titleCase(line.availability)}</span>
          )}
        </div>
        <div className="cd-line-controls">
          <div className="qty qty-sm">
            <button
              type="button"
              disabled={busy || line.quantity <= 1}
              onClick={() => onQuantity(line.quantity - 1)}
              aria-label={`Decrease ${line.title}`}
            >
              <IconMinus size={12} />
            </button>
            <span>{line.quantity}</span>
            <button
              type="button"
              disabled={busy}
              onClick={() => onQuantity(line.quantity + 1)}
              aria-label={`Increase ${line.title}`}
            >
              <IconPlus size={12} />
            </button>
          </div>
          <button type="button" className="cd-remove" disabled={busy} onClick={() => onQuantity(0)}>
            <IconTrash size={12} /> Remove
          </button>
        </div>
      </div>
      <strong className="cd-line-total">{formatAmount(line.line_total, currency)}</strong>
    </li>
  )
}

type OpenCheckout = NonNullable<CartReply['checkout']>

/** The UCP checkout status as a delivery-style step: details, payment, placed. */
const STEPS: Record<string, { label: string; step: number; tone: 'warning' | 'accent' | 'success' | 'neutral' }> = {
  incomplete: { label: 'Delivery details needed', step: 1, tone: 'warning' },
  requires_escalation: { label: 'Ready for payment on the store', step: 2, tone: 'accent' },
  ready_for_complete: { label: 'Ready for payment', step: 2, tone: 'accent' },
  complete_in_progress: { label: 'Store is placing the order', step: 3, tone: 'accent' },
  completed: { label: 'Order placed', step: 3, tone: 'success' },
  canceled: { label: 'Checkout cancelled', step: 0, tone: 'neutral' },
}

function addressLine(address: Record<string, string>) {
  return [address.street_address, address.address_locality, address.address_region, address.postal_code]
    .filter(Boolean)
    .join(', ')
}

function CheckoutStatus({ checkout, waiting }: { checkout: OpenCheckout; waiting: boolean }) {
  const state = STEPS[checkout.status] ?? { label: titleCase(checkout.status), step: 1, tone: 'neutral' as const }
  const step = waiting && state.step === 2 ? 2.5 : state.step
  const option = checkout.shipping_options.find((o) => o.id === checkout.selected_shipping_id)
  const where = addressLine(checkout.address)
  return (
    <section className="cd-status">
      <header className="cd-status-head">
        <div>
          <span className="cd-status-eyebrow">Checkout in progress · {checkout.store}</span>
          <strong>{waiting && state.step === 2 ? 'Waiting for your payment' : state.label}</strong>
        </div>
        <span className={`badge ${state.tone === 'accent' ? 'accent' : state.tone}`}>{checkout.store}</span>
      </header>

      <ol className="cd-steps" aria-label="Checkout progress">
        {['Details', 'Payment', 'Order placed'].map((label, index) => (
          <li key={label} className={step > index + 1 ? 'done' : step >= index + 1 ? 'current' : ''}>
            <i aria-hidden="true">{step > index + 1 ? <IconCheck size={10} /> : index + 1}</i>
            {label}
          </li>
        ))}
      </ol>

      <dl className="cd-status-facts">
        <div>
          <dt>
            <IconTruck size={13} /> Delivery
          </dt>
          <dd>{option ? `${option.title} · ${option.amount === 0 ? 'Free' : formatAmount(option.amount, checkout.currency)}` : 'Not chosen yet'}</dd>
        </div>
        <div>
          <dt>
            <IconMapPin size={13} /> Ship to
          </dt>
          <dd>{where || 'Add a delivery address on the checkout'}</dd>
        </div>
      </dl>

      <div className="cd-status-totals">
        {checkout.totals.map((total, index) => (
          <div key={`${total.type}-${index}`} className={total.type === 'total' ? 'grand' : ''}>
            <span>{total.display_text ?? titleCase(total.type)}</span>
            <span>{formatAmount(total.amount, checkout.currency)}</span>
          </div>
        ))}
      </div>
    </section>
  )
}

function Orders({ orders }: { orders: PlacedOrder[] }) {
  return (
    <section className="cd-orders">
      <h4>Your orders</h4>
      {orders.map((order, index) => (
        <article key={order.order_id ?? index} className="cd-order">
          <header>
            <span className="cd-order-icon">
              <IconCheck size={13} />
            </span>
            <div>
              <strong>{order.store} order placed</strong>
              {order.order_id && <span className="mono">#{order.order_id.split('/').pop()}</span>}
            </div>
            <strong className="cd-order-total">{formatAmount(order.total, order.currency)}</strong>
          </header>
          <ul>
            {order.line_items.map((line) => (
              <li key={line.id}>
                {line.quantity} × {line.title}
              </li>
            ))}
          </ul>
          <p>
            <IconClock size={12} /> {order.delivery ? `${order.delivery} · ` : ''}
            {addressLine(order.address) || 'Delivery details are with the store'}
          </p>
          {order.order_url && (
            <a className="btn btn-sm" href={order.order_url} target="_blank" rel="noopener noreferrer">
              Track order on {order.store} <IconExternal size={12} />
            </a>
          )}
        </article>
      ))}
    </section>
  )
}

export function CartDrawer() {
  const { cartOpen, setCartOpen, getSessionId, applyReply, startCheckout, send, sending, awaitingPayment } = useChat()
  const [checkout, setCheckout] = useState<CartReply['checkout']>(null)
  const [orders, setOrders] = useState<PlacedOrder[]>([])
  const [carts, setCarts] = useState<Cart[]>([])
  const [notices, setNotices] = useState<Notice[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busyLine, setBusyLine] = useState<string | null>(null)

  const close = useCallback(() => setCartOpen(false), [setCartOpen])

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const reply = await api.cart(getSessionId())
      applyReply(reply)
      const parsed = parse(reply.blocks)
      setCarts(parsed.carts)
      setNotices(parsed.notices)
      setCheckout(reply.checkout ?? null)
      setOrders(reply.orders ?? [])
    } catch (err) {
      setError(err instanceof AgentError ? err.message : 'Could not load the cart.')
    } finally {
      setLoading(false)
    }
  }, [getSessionId, applyReply])

  // Fresh every time it opens, and again when a chat turn finishes while it is open.
  useEffect(() => {
    if (cartOpen && !sending) void load()
  }, [cartOpen, sending, load])

  const setQuantity = async (line: CartLine, quantity: number, storeId?: string | null) => {
    const sid = getSessionId()
    if (!sid) return
    setBusyLine(line.variant_id)
    setError(null)
    try {
      const reply = await api.cartQuantity(sid, line.variant_id, quantity)
      applyReply(reply)
      const parsed = parse(reply.blocks)
      setCarts(parsed.carts)
      setNotices(parsed.notices)
      // Changing a cart closes that store's open checkout (it no longer matches the cart).
      if (storeId && checkout?.store_id === storeId) setCheckout(null)
    } catch (err) {
      setError(err instanceof AgentError ? err.message : 'Could not update the cart.')
    } finally {
      setBusyLine(null)
    }
  }

  const goToCheckout = (cart: Cart) => {
    close()
    if (cart.store_id && cart.store) startCheckout(cart.store_id, cart.store)
    else send('Checkout')
  }

  const count = carts.reduce((sum, cart) => sum + cart.lines.reduce((n, line) => n + line.quantity, 0), 0)
  const currencies = new Set(carts.map((cart) => cart.currency))
  const grand = currencies.size === 1 ? carts.reduce((sum, cart) => sum + cart.subtotal, 0) : null
  const empty = !loading && carts.length === 0 && !checkout && orders.length === 0
  // Nothing can be changed while the popup is still loading, so requests never overlap.
  const locked = sending || loading || busyLine !== null

  return (
    <Drawer
      open={cartOpen}
      onClose={close}
      title={
        <span className="cd-title">
          Your cart {count > 0 && <span className="badge accent mono">{count}</span>}
        </span>
      }
      subtitle={
        carts.length > 1
          ? `Items from ${carts.length} stores · each store checks out separately`
          : carts.length === 1
            ? `Shipping from ${carts[0].store ?? 'one store'}`
            : 'Items you add in the chat appear here'
      }
      footer={
        carts.length === 0 ? undefined : (
          <div className="cd-foot">
            <div className="cd-foot-row">
              <span>Subtotal ({count} item{count === 1 ? '' : 's'})</span>
              <strong>{grand !== null ? formatAmount(grand, [...currencies][0] || undefined) : 'See each store'}</strong>
            </div>
            <p className="cd-foot-note">Shipping and taxes are calculated at checkout.</p>
            {carts.length === 1 && (
              <button type="button" className="btn btn-primary btn-block cd-cta" disabled={locked} onClick={() => goToCheckout(carts[0])}>
                <IconLock size={14} /> {checkout?.store_id === carts[0].store_id ? 'Continue checkout' : 'Secure checkout'}
              </button>
            )}
            <button type="button" className="btn btn-ghost btn-block" onClick={close}>
              Continue shopping
            </button>
          </div>
        )
      }
    >
      {error && <div className="message error">{error}</div>}
      {notices.map((notice, index) => (
        <div key={index} className={`message ${notice.tone}`}>
          {notice.text}
        </div>
      ))}

      {loading && carts.length === 0 && (
        <div className="cd-skeleton" aria-label="Loading cart">
          {[0, 1, 2].map((i) => (
            <div key={i} className="cd-skeleton-row">
              <span />
              <span>
                <i />
                <i />
              </span>
            </div>
          ))}
        </div>
      )}

      {empty && !error && (
        <div className="cd-empty">
          <span className="cd-empty-icon">
            <IconBag size={28} />
          </span>
          <h4>Your cart is empty</h4>
          <p>Ask the assistant for something you need and add it from the results.</p>
          <div className="cd-empty-actions">
            {['Sofas under $1,500', 'Everyday sneakers', 'Car detailing kits'].map((idea) => (
              <button
                key={idea}
                type="button"
                className="chip"
                disabled={sending}
                onClick={() => {
                  close()
                  send(idea)
                }}
              >
                {idea}
              </button>
            ))}
          </div>
        </div>
      )}

      {checkout && <CheckoutStatus checkout={checkout} waiting={awaitingPayment !== null} />}

      {carts.map((cart) => (
        <section key={cart.store_id ?? cart.store ?? 'cart'} className="cd-store">
          <header className="cd-store-head">
            <span className="cd-store-mark">{(cart.store ?? 'S').charAt(0).toUpperCase()}</span>
            <div>
              <strong>{cart.store ?? 'Store'}</strong>
              <span>
                {cart.lines.reduce((n, line) => n + line.quantity, 0)} item
                {cart.lines.reduce((n, line) => n + line.quantity, 0) === 1 ? '' : 's'}
              </span>
            </div>
            <strong className="cd-store-sub">{formatAmount(cart.subtotal, cart.currency || undefined)}</strong>
          </header>
          <ul className="cd-lines">
            {cart.lines.map((line) => (
              <Line
                key={line.variant_id}
                line={line}
                currency={cart.currency || 'USD'}
                busy={locked}
                pending={busyLine === line.variant_id}
                onQuantity={(quantity) => void setQuantity(line, quantity, cart.store_id)}
              />
            ))}
          </ul>
          {carts.length > 1 && (
            <button type="button" className="btn btn-primary btn-block btn-sm" disabled={locked} onClick={() => goToCheckout(cart)}>
              <IconLock size={13} /> {checkout?.store_id === cart.store_id ? `Continue ${cart.store} checkout` : `Checkout ${cart.store}`}
            </button>
          )}
        </section>
      ))}

      {orders.length > 0 && <Orders orders={orders} />}

      {carts.length > 0 && (
        <ul className="cd-trust">
          <li>
            <IconShield size={14} /> Secure payment on the store’s checkout
          </li>
          <li>
            <IconTruck size={14} /> Delivery options shown at checkout
          </li>
        </ul>
      )}
    </Drawer>
  )
}
