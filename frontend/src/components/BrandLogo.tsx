/**
 * The Shopping Assistant mark, "Intent → Purchase": a chat bubble (the shopper's
 * intent) whose check mark breaks out of it as an arrow (the purchase done).
 * It echoes the line on the welcome screen, "From intent to purchase, in seconds".
 * The same drawing is public/favicon.svg, so keep the two in step.
 */

import { useId } from 'react'

export function BrandLogo({ size = 36, className }: { size?: number; className?: string }) {
  // Unique gradient id: the logo can appear more than once on a screen.
  const tile = `sa-tile-${useId().replace(/:/g, '')}`

  return (
    <svg className={className} width={size} height={size} viewBox="0 0 40 40" role="img" aria-label="Shopping Assistant">
      <defs>
        <linearGradient id={tile} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#3940c9" />
          <stop offset="1" stopColor="#7c4dff" />
        </linearGradient>
      </defs>

      <rect width="40" height="40" rx="11" fill={`url(#${tile})`} />

      {/* The bubble, left open at the top right where the arrow breaks out */}
      <path
        d="M8 15.5a6 6 0 0 1 6-6h8.2M28.5 19v3.5a6 6 0 0 1-6 6h-6.8l-5.4 4.2v-4.6A6 6 0 0 1 8 22.5"
        fill="none"
        stroke="#fff"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />

      {/* Check mark that becomes the arrow */}
      <path d="M13.5 18.8l4 4L31 9.3" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M25.2 9.3H31v5.8" fill="none" stroke="#7ef0ff" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}
