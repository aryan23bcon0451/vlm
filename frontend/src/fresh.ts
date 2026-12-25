import type { Region } from './api'

/** Drops detected boxes that mostly cover, or are covered by, something already drawn. */
export function freshBoxes(boxes: number[][], regions: Region[]): number[][] {
  return boxes.filter(([x1, y1, x2, y2]) => !regions.some(r => {
    const xs = r.coords.filter((_, i) => i % 2 === 0), ys = r.coords.filter((_, i) => i % 2)
    const [a, b, c, d] = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]
    if (r.type === 'point') return a >= x1 && a <= x2 && b >= y1 && b <= y2
    const w = Math.min(x2, c) - Math.max(x1, a), h = Math.min(y2, d) - Math.max(y1, b)
    return w > 0 && h > 0 && w * h > 0.5 * Math.min((x2 - x1) * (y2 - y1), (c - a) * (d - b))
  }))
}
