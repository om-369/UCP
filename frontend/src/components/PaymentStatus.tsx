/**
 * The payment hand-off, seen from the chat.
 *
 * Payment happens on the store's own checkout page in another tab, so this app
 * cannot see it directly. While the shopper is there, PaymentBanner shows that we
 * are waiting and asks the store on a timer and whenever they come back to this tab.
 * Once the store gives a final answer, PaymentResult records it in the conversation.
 *
 * UCP has no "payment failed" status: a declined payment simply leaves the checkout
 * open. So "not confirmed yet" is shown with a way to try again, not as a failure.
 */

import { useState } from 'react'

import { formatAmount } from '../lib/format'
import type { PaymentStatus } from '../lib/types'
import { useChat } from '../state/ChatContext'
import { IconAlert, IconCheck, IconClock, IconExternal, IconRefresh } from './icons'

export function PaymentBanner() {
  const { awaitingPayment, checkPayment, dismissPayment, cancelCheckout, sending } = useChat()
  // Cancelling asks once, inside the banner (no browser dialog).
  const [confirmCancel, setConfirmCancel] = useState(false)
  if (!awaitingPayment) return null
  const { store, url, last, checking, checkedAt } = awaitingPayment

  const processing = last === 'processing'
  const notYet = last === 'pending' && checkedAt !== undefined
  const unreachable = last === 'unknown'

  return (
    <div className={`paybanner${processing ? ' processing' : notYet ? ' notyet' : ''}`} role="status" aria-live="polite">
      <span className="paybanner-icon">
        {notYet || unreachable ? <IconAlert size={16} /> : <span className="paybanner-spinner" />}
      </span>
      <div className="paybanner-text">
        <strong>
          {processing
            ? `${store} is placing your order…`
            : notYet
              ? `${store} hasn’t confirmed a payment yet`
              : unreachable
                ? `Couldn’t reach ${store} to check the payment`
                : `Waiting for your payment on ${store}`}
        </strong>
        <span>
          {notYet
            ? 'If the payment was declined or you closed the page, you can return to it and try again.'
            : 'Finish paying in the store’s tab. This updates automatically when you come back.'}
          {checkedAt && (
            <em>
              {' '}
              · checked {new Date(checkedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
            </em>
          )}
        </span>
      </div>
      {confirmCancel ? (
        <div className="paybanner-actions paybanner-confirm">
          <span>Cancel the {store} checkout? No order will be placed.</span>
          <button type="button" className="btn btn-sm btn-ghost" onClick={() => setConfirmCancel(false)}>
            Keep it
          </button>
          <button
            type="button"
            className="btn btn-sm btn-danger"
            disabled={sending}
            onClick={() => {
              setConfirmCancel(false)
              cancelCheckout()
            }}
          >
            Yes, cancel
          </button>
        </div>
      ) : (
      <div className="paybanner-actions">
        <a className="btn btn-sm" href={url} target="_blank" rel="noopener noreferrer">
          {notYet ? 'Retry payment' : 'Open payment page'} <IconExternal size={12} />
        </a>
        <button type="button" className="btn btn-sm btn-primary" disabled={checking} onClick={checkPayment}>
          <IconRefresh size={12} /> {checking ? 'Checking…' : 'I’ve paid'}
        </button>
        <button type="button" className="btn btn-sm btn-ghost" onClick={dismissPayment} title="Stop checking">
          Dismiss
        </button>
        <button
          type="button"
          className="btn btn-sm btn-ghost paybanner-cancel"
          disabled={sending}
          onClick={() => setConfirmCancel(true)}
          title={`Cancel the ${store} checkout`}
        >
          Cancel checkout
        </button>
      </div>
      )}
    </div>
  )
}

/** The outcome of a store payment, added to the transcript. */
export function PaymentResult({ payment }: { payment: PaymentStatus }) {
  const { send, sending } = useChat()
  const store = payment.store ?? 'the store'
  const total = payment.total && payment.currency ? formatAmount(payment.total, payment.currency) : null

  if (payment.status === 'completed') {
    return (
      <div className="payresult success">
        <span className="payresult-icon">
          <IconCheck size={20} />
        </span>
        <div className="payresult-body">
          <span className="payresult-eyebrow">Payment confirmed</span>
          <h4>Your {store} order is placed</h4>
          <dl>
            {payment.order_id && (
              <div>
                <dt>Order</dt>
                <dd className="mono">{payment.order_id.split('/').pop()}</dd>
              </div>
            )}
            {total && (
              <div>
                <dt>Paid</dt>
                <dd>{total}</dd>
              </div>
            )}
          </dl>
          <p>Look out for the receipt and shipping updates from {store}.</p>
          <div className="payresult-actions">
            {payment.order_url && (
              <a className="btn btn-sm btn-primary" href={payment.order_url} target="_blank" rel="noopener noreferrer">
                View order <IconExternal size={12} />
              </a>
            )}
            <button type="button" className="btn btn-sm" disabled={sending} onClick={() => send('Find something else')}>
              Keep shopping
            </button>
          </div>
        </div>
      </div>
    )
  }

  const canceled = payment.status === 'canceled'
  return (
    <div className="payresult failed">
      <span className="payresult-icon">{canceled ? <IconAlert size={20} /> : <IconClock size={20} />}</span>
      <div className="payresult-body">
        <span className="payresult-eyebrow">Payment not completed</span>
        <h4>{canceled ? `The ${store} checkout was canceled` : `The ${store} checkout expired`}</h4>
        <p>
          {store} did not place an order. If your items are still in the cart, you can check out again whenever you
          are ready.
        </p>
        <div className="payresult-actions">
          <button type="button" className="btn btn-sm btn-primary" disabled={sending} onClick={() => send(`Checkout ${store}`)}>
            Try checkout again
          </button>
          <button type="button" className="btn btn-sm" disabled={sending} onClick={() => send("What's in my cart?")}>
            View cart
          </button>
        </div>
      </div>
    </div>
  )
}
