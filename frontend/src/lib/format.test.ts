import { describe, expect, it } from 'vitest'

import { buyerName, discountPercent, formatAmount, formatDate, formatTime, initials, money, titleCase } from './format'

describe('format', () => {
  it('formats minor units in the currency’s own exponent', () => {
    expect(formatAmount(79900, 'USD')).toBe('$799')
    expect(formatAmount(112990, 'USD')).toBe('$1,129.90')
    expect(formatAmount(1500, 'JPY')).toContain('1,500')
    expect(money({ amount: 250, currency: 'USD' })).toBe('$2.50')
  })

  it('works out discounts, names, initials and labels', () => {
    expect(discountPercent({ amount: 70, currency: 'USD' }, { amount: 100, currency: 'USD' })).toBe(30)
    expect(discountPercent({ amount: 100, currency: 'USD' })).toBeNull()
    expect(discountPercent({ amount: 100, currency: 'USD' }, { amount: 90, currency: 'USD' })).toBeNull()
    expect(buyerName({ first_name: 'Harry', last_name: null, email: null, phone: null })).toBe('Harry')
    expect(buyerName(null)).toBeNull()
    expect(initials('Harry James Potter')).toBe('HJ')
    expect(titleCase('ready_for-complete')).toBe('Ready For Complete')
  })

  it('formats dates and times, with a dash for a missing date', () => {
    expect(formatDate()).toBe('—')
    expect(formatDate('2026-11-27T10:00:00Z')).toMatch(/2026/)
    expect(formatTime('2026-11-27T10:00:00Z')).toMatch(/\d{2}/)
  })
})
