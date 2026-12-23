import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { Markdown } from './markdown'

describe('Markdown', () => {
  it('renders bold, inline code and https links', () => {
    const { container } = render(<Markdown text="**Pay $799** with `code` at [the store](https://store.test/pay)." />)
    expect(container.querySelector('strong')).toHaveTextContent('Pay $799')
    expect(container.querySelector('code')).toHaveTextContent('code')
    const link = screen.getByRole('link', { name: 'the store' })
    expect(link).toHaveAttribute('href', 'https://store.test/pay')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('never turns http or script links into links', () => {
    render(<Markdown text="[a](http://x.test) [b](javascript:alert(1)) [c](https://bad url)" />)
    expect(screen.queryByRole('link')).toBeNull()
    expect(screen.getByText(/\[a\]\(http:\/\/x\.test\)/)).toBeInTheDocument()
  })

  it('leaves unclosed or empty markers as plain text', () => {
    const { container } = render(<Markdown text="**open [label] `` `tick" />)
    expect(container.querySelector('strong')).toBeNull()
    expect(container.querySelector('code')).toBeNull()
    expect(container.textContent).toBe('**open [label] `` `tick')
  })

  it('groups dash and star lines into one list and keeps paragraphs apart', () => {
    const { container } = render(<Markdown text={'Intro\n- one\n* **two**\n\nOutro\n-not a bullet'} />)
    const items = container.querySelectorAll('li')
    expect(items).toHaveLength(2)
    expect(items[1].querySelector('strong')).toHaveTextContent('two')
    expect(container.querySelectorAll('p')).toHaveLength(3)
  })
})
