/**
 * Minimal markdown renderer for assistant text.
 *
 * The agent only ever emits bold, inline code, links and dash bullets, so a
 * full markdown dependency would be several kilobytes to render four rules. Input
 * is never inserted as HTML — every token becomes a React node.
 */

import { Fragment, type ReactNode } from 'react'

/** Where `close` next appears after `from`, or -1; an empty span does not count. */
function closing(text: string, close: string, from: number): number {
  const at = text.indexOf(close, from)
  return at > from ? at : -1
}

/**
 * Bold (**x**), inline code (`x`) and links ([x](https://…)), found by a single left-to-right
 * scan rather than a regex, so long or odd input never backtracks. Only https links become
 * links; anything else (http, javascript:, …) stays plain text.
 */
function inline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = []
  let plain = ''
  let i = 0
  const push = (node: ReactNode) => {
    if (plain) nodes.push(<Fragment key={`${keyPrefix}-t${nodes.length}`}>{plain}</Fragment>)
    plain = ''
    nodes.push(node)
  }

  while (i < text.length) {
    const key = `${keyPrefix}-${nodes.length}`
    if (text.startsWith('**', i)) {
      const end = closing(text, '**', i + 2)
      if (end !== -1) {
        push(<strong key={key}>{text.slice(i + 2, end)}</strong>)
        i = end + 2
        continue
      }
    } else if (text.startsWith('``', i)) {
      // An empty pair is plain text, and must not pair with a later backtick.
      plain += '``'
      i += 2
      continue
    } else if (text[i] === '`') {
      const end = closing(text, '`', i + 1)
      if (end !== -1) {
        push(<code key={key}>{text.slice(i + 1, end)}</code>)
        i = end + 1
        continue
      }
    } else if (text[i] === '[') {
      const labelEnd = closing(text, ']', i + 1)
      if (labelEnd !== -1 && text[labelEnd + 1] === '(') {
        const urlEnd = text.indexOf(')', labelEnd + 2)
        const url = urlEnd === -1 ? '' : text.slice(labelEnd + 2, urlEnd)
        if (url.startsWith('https://') && !/\s/.test(url)) {
          push(
            <a key={key} href={url} target="_blank" rel="noopener noreferrer">
              {text.slice(i + 1, labelEnd)}
            </a>,
          )
          i = urlEnd + 1
          continue
        }
      }
    }
    plain += text[i]
    i += 1
  }
  if (plain) nodes.push(<Fragment key={`${keyPrefix}-t${nodes.length}`}>{plain}</Fragment>)
  return nodes
}

/** The text of a "- item" or "* item" line, or null when the line is not a bullet. */
function bulletText(line: string): string | null {
  const trimmed = line.trimStart()
  if ((trimmed.startsWith('- ') || trimmed.startsWith('* ')) && trimmed.length > 2) return trimmed.slice(2).trimStart()
  return null
}

export function Markdown({ text }: { text: string }) {
  const lines = text.split('\n')
  const nodes: ReactNode[] = []
  let bullets: string[] = []

  const flush = () => {
    if (!bullets.length) return
    nodes.push(
      <ul key={`ul-${nodes.length}`}>
        {bullets.map((item, index) => (
          <li key={index}>{inline(item, `li-${nodes.length}-${index}`)}</li>
        ))}
      </ul>,
    )
    bullets = []
  }

  for (const line of lines) {
    const bullet = bulletText(line)
    if (bullet !== null) {
      bullets.push(bullet)
      continue
    }
    flush()
    if (line.trim()) {
      nodes.push(<p key={`p-${nodes.length}`}>{inline(line, `p-${nodes.length}`)}</p>)
    }
  }
  flush()

  return <>{nodes}</>
}
