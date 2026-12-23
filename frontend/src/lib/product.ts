import type { ProductCard } from './types'

export const MAX_COMPARE_ITEMS = 4

export function productCompareKey(product: ProductCard): string | null {
  const merchant = product.merchant_id || product.merchant_name || product.brand
  return merchant ? JSON.stringify([merchant, product.id]) : null
}
