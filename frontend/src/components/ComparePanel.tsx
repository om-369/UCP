import { useEffect } from 'react'

import { money, titleCase } from '../lib/format'
import { MAX_COMPARE_ITEMS, productCompareKey } from '../lib/product'
import type { CompareSelection, ProductCard } from '../lib/types'
import { useChat } from '../state/ChatContext'

function selectedVariant(item: CompareSelection) {
  const variants = item.product.variants ?? []
  return (
    variants.find((variant) => variant.id === item.variant_id) ??
    variants.find((variant) => variant.label === item.product.variant_label) ??
    variants[0]
  )
}

function availability(product: ProductCard, variant: ReturnType<typeof selectedVariant>) {
  if (variant?.status) return titleCase(variant.status)
  if (variant) return variant.available ? 'In stock' : 'Out of stock'
  return product.availability ? titleCase(product.availability) : 'Not provided'
}

function rating(product: ProductCard) {
  if (!product.rating) return 'Not provided'
  const count = product.rating.count ? ` (${product.rating.count.toLocaleString()} reviews)` : ''
  return `${product.rating.value} / ${product.rating.scale_max}${count}`
}

function valueFor(item: CompareSelection, row: string) {
  const product = item.product
  const variant = selectedVariant(item)
  switch (row) {
    case 'Merchant':
      return product.merchant_name || product.brand || 'Unknown store'
    case 'Price':
      return money(variant?.price ?? product.price)
    case 'Selected option':
      return variant?.label ?? product.variant_label ?? 'Default'
    case 'Availability':
      return availability(product, variant)
    case 'Stock':
      return variant?.stock ?? product.stock ?? 'Not provided'
    case 'Rating':
      return rating(product)
    case 'List price': {
      const listPrice = variant?.list_price ?? product.list_price
      return listPrice ? money(listPrice) : 'Not provided'
    }
    default:
      return 'Not provided'
  }
}

const COMPARISON_ROWS = ['Merchant', 'Price', 'Selected option', 'Availability', 'Stock', 'Rating', 'List price']

export function ComparePanel() {
  const {
    compareItems,
    compareOpen,
    setCompareOpen,
    removeCompared,
    clearCompare,
  } = useChat()

  useEffect(() => {
    if (!compareOpen) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setCompareOpen(false)
    }
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.body.style.overflow = previousOverflow
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [compareOpen, setCompareOpen])

  if (!compareItems.length) return null

  return (
    <>
      <section className="compare-launcher" aria-label="Product comparison controls">
        <div className="compare-launcher-copy">
          <strong>{compareItems.length} of {MAX_COMPARE_ITEMS} selected</strong>
          <span>{compareItems.length < 2 ? 'Select one more product to compare.' : 'Compare selected products.'}</span>
        </div>
        <div className="compare-launcher-actions">
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={compareItems.length < 2}
            onClick={() => setCompareOpen(true)}
          >
            Compare products ({compareItems.length})
          </button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={clearCompare}>
            Clear
          </button>
        </div>
      </section>

      {compareOpen && (
        <div className="compare-overlay">
          <button
            type="button"
            className="compare-backdrop"
            onClick={() => setCompareOpen(false)}
            aria-label="Close product comparison"
            tabIndex={-1}
          />
          <section className="compare-dialog" role="dialog" aria-modal="true" aria-label="Compare products">
            <header className="compare-dialog-head">
              <div>
                <h2>Compare products</h2>
                <p>Prices use each store’s currency. Shipping, taxes and final availability may differ.</p>
              </div>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setCompareOpen(false)}>
                Close
              </button>
            </header>

            <div className="compare-table-wrap">
              <table className="compare-table">
                <caption className="visually-hidden">Comparison of selected products</caption>
                <thead>
                  <tr>
                    <th scope="col">Feature</th>
                    {compareItems.map((item) => (
                      <th
                        scope="col"
                        key={productCompareKey(item.product) ?? item.product.id}
                      >
                        <div className="compare-product-heading">
                          {item.product.image && <img src={item.product.image} alt="" />}
                          <strong>{item.product.title}</strong>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            onClick={() => removeCompared(item.product)}
                            aria-label={`Remove ${item.product.title} from comparison`}
                          >
                            Remove
                          </button>
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {COMPARISON_ROWS.map((row) => (
                    <tr key={row}>
                      <th scope="row">{row}</th>
                      {compareItems.map((item) => (
                        <td key={productCompareKey(item.product) ?? item.product.id}>
                          {valueFor(item, row)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </>
  )
}
