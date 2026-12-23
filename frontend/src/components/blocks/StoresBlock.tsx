/**
 * "Which stores can you shop at?": one card per partner store, with its logo,
 * what it sells and a quick way to start shopping there.
 */

import { useState } from 'react'

import { titleCase } from '../../lib/format'
import type { StoreCard } from '../../lib/types'
import { useChat } from '../../state/ChatContext'
import { IconExternal } from '../icons'

/** Categories shown on a card before the rest fold into "+N more". */
const SHOWN = 3

function Logo({ store }: { store: StoreCard }) {
  const [failed, setFailed] = useState(false)
  return (
    <span className="storecard-logo">
      {store.logo && !failed ? (
        <img src={store.logo} alt={`${store.name} logo`} onError={() => setFailed(true)} />
      ) : (
        <span aria-hidden="true">{store.name.charAt(0).toUpperCase()}</span>
      )}
    </span>
  )
}

export function StoresBlock({ stores }: { stores: StoreCard[] }) {
  const { send, sending } = useChat()
  // Stores whose full category list is open ("+N more" pressed).
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const toggle = (id: string) =>
    setExpanded((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  const available = stores.filter((store) => store.available).length

  return (
    <section className="storesblock" aria-label="Partner stores">
      <header className="storesblock-head">
        <strong>Partner stores</strong>
        <span>
          {available} of {stores.length} available now
        </span>
      </header>

      <div className="storesblock-grid">
        {stores.map((store) => {
          const primary = store.categories[0]
          const open = expanded.has(store.id)
          const extra = store.categories.length - SHOWN
          const shown = open ? store.categories : store.categories.slice(0, SHOWN)
          return (
            <article key={store.id} className={`storecard${store.available ? '' : ' offline'}`}>
              <div className="storecard-top">
                <Logo store={store} />
                <div className="storecard-title">
                  <h4 className="truncate">{store.name}</h4>
                  <span className={`storecard-status ${store.available ? 'ok' : 'bad'}`}>
                    <i aria-hidden="true" />
                    {store.available ? 'Open for orders' : 'Unavailable right now'}
                  </span>
                </div>
                <a
                  className="storecard-visit"
                  href={store.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={`Visit ${store.name}`}
                  aria-label={`Visit ${store.name} website`}
                >
                  <IconExternal size={14} />
                </a>
              </div>

              {store.categories.length > 0 && (
                <ul className={`storecard-tags${open ? ' open' : ''}`} aria-label={`Shop ${store.name} by category`}>
                  {shown.map((category) => (
                    <li key={category}>
                      <button
                        type="button"
                        disabled={sending || !store.available}
                        onClick={() => send(`Show me ${category} at ${store.name}`)}
                        title={`Show ${category} at ${store.name}`}
                      >
                        {titleCase(category)}
                      </button>
                    </li>
                  ))}
                  {extra > 0 && (
                    <li className="more">
                      <button type="button" onClick={() => toggle(store.id)} aria-expanded={open}>
                        {open ? 'Show less' : `+${extra} more`}
                      </button>
                    </li>
                  )}
                </ul>
              )}

              <button
                type="button"
                className="btn storecard-shop"
                disabled={sending || !store.available}
                onClick={() => send(primary ? `Show me popular ${primary} at ${store.name}` : `What does ${store.name} sell?`)}
              >
                Shop {store.name}
                <span aria-hidden="true">→</span>
              </button>
            </article>
          )
        })}
      </div>
    </section>
  )
}
