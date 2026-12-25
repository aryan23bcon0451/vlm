import type { Link } from './api'

/** Keeps phrase links attached to the right words while the caption is edited. */
export function shiftLinks(before: string, after: string, links: Link[]): Link[] {
  let p = 0
  while (p < before.length && p < after.length && before[p] === after[p]) p++
  let s = 0
  while (s < before.length - p && s < after.length - p && before[before.length - 1 - s] === after[after.length - 1 - s]) s++
  const editEnd = before.length - s, delta = after.length - before.length
  return links.flatMap(l => {
    if (l.end <= p) return [l]
    if (l.start >= editEnd) return [{ ...l, start: l.start + delta, end: l.end + delta }]
    // Edit inside the phrase: it grows or shrinks. Anything else breaks the link.
    if (l.start <= p && l.end >= editEnd && l.end + delta > l.start) return [{ ...l, end: l.end + delta }]
    return []
  })
}
