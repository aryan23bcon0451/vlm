import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Circle, Group, Image as KImage, Label, Layer, Line, Stage, Tag, Text as KText } from 'react-konva'
import type Konva from 'konva'
import { Maximize, Minus, Plus } from 'lucide-react'
import type { Region } from './api'

export type Tool = 'select' | 'box' | 'polygon' | 'point' | 'pan'
type Props = {
  url: string; width: number; height: number; regions: Region[]; selected: string[]
  tool?: Tool; readOnly?: boolean
  colorOf: (label: string) => string
  onSelect?: (ids: string[]) => void
  onCreate?: (type: Region['type'], coords: number[]) => void
  onChange?: (id: string, coords: number[]) => void
}
const AMBER = '#fdb913'
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))
const r1 = (v: number) => Math.round(v * 10) / 10
const outline = (r: Region) => {
  const c = r.coords
  return r.type === 'box' ? [c[0], c[1], c[2], c[1], c[2], c[3], c[0], c[3]] : c
}

export default function Canvas({ url, width, height, regions, selected, tool = 'select', readOnly, colorOf, onSelect, onCreate, onChange }: Props) {
  const wrap = useRef<HTMLDivElement>(null)
  const stage = useRef<Konva.Stage>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [view, setView] = useState({ s: 1, x: 0, y: 0 })
  const [img, setImg] = useState<HTMLImageElement>()
  const [failed, setFailed] = useState(false)
  const [draft, setDraft] = useState<number[]>([])
  const [cursor, setCursor] = useState<[number, number] | null>(null)
  const [live, setLive] = useState<Region | null>(null) // shape being resized, before it is committed
  const pan = useRef<{ x: number; y: number } | null>(null)
  const boxing = useRef(false)
  const [space, setSpace] = useState(false)

  useEffect(() => {
    setImg(undefined); setFailed(false)
    const el = new window.Image()
    let on = true
    el.onload = () => on && setImg(el)
    el.onerror = () => on && setFailed(true)
    el.src = url
    return () => { on = false }
  }, [url])

  useLayoutEffect(() => {
    const el = wrap.current!
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  const fit = useCallback(() => {
    if (!size.w || !size.h) return
    const left = readOnly ? 16 : 76 // room for the toolbar
    const s = Math.min((size.w - left - 16) / width, (size.h - 32) / height)
    setView({ s, x: left + (size.w - left - 16 - width * s) / 2, y: (size.h - height * s) / 2 })
  }, [size, width, height, readOnly])
  useEffect(fit, [fit])

  useEffect(() => { setDraft([]); boxing.current = false }, [tool, url])
  const finishPolygon = (pts = draft) => {
    if (tool === 'polygon' && pts.length >= 6) onCreate?.('polygon', pts)
    setDraft([])
  }
  useEffect(() => {
    const typing = (e: KeyboardEvent) => (e.target as HTMLElement).closest?.('input,textarea,select,button,a')
    const down = (e: KeyboardEvent) => {
      if (typing(e)) return
      if (e.key === ' ') { e.preventDefault(); setSpace(true) }
      if (e.key === 'Escape') { setDraft([]); boxing.current = false }
      if (e.key === 'Enter') finishPolygon()
    }
    const up = (e: KeyboardEvent) => e.key === ' ' && setSpace(false)
    addEventListener('keydown', down); addEventListener('keyup', up)
    return () => { removeEventListener('keydown', down); removeEventListener('keyup', up) }
  })

  const zoom = (factor: number, at = { x: size.w / 2, y: size.h / 2 }) => setView(v => {
    const s = clamp(v.s * factor, 0.02, 40)
    return { s, x: at.x - ((at.x - v.x) / v.s) * s, y: at.y - ((at.y - v.y) / v.s) * s }
  })
  const pos = (): [number, number] => {
    const p = stage.current?.getPointerPosition() ?? { x: 0, y: 0 }
    return [r1(clamp((p.x - view.x) / view.s, 0, width)), r1(clamp((p.y - view.y) / view.s, 0, height))]
  }
  const panning = tool === 'pan' || space

  const down = (e: Konva.KonvaEventObject<PointerEvent>) => {
    (document.activeElement as HTMLElement | null)?.blur() // so shortcuts reach the canvas, not a text field
    if (panning || e.evt.button === 1) { pan.current = { x: e.evt.clientX - view.x, y: e.evt.clientY - view.y }; return }
    if (e.evt.button !== 0) return
    const [x, y] = pos()
    if (tool === 'box') { boxing.current = true; setDraft([x, y, x, y]) }
    else if (tool === 'point') onCreate?.('point', [x, y])
    else if (tool === 'polygon') {
      const near = draft.length >= 6 && Math.hypot(draft[0] - x, draft[1] - y) * view.s < 10
      if (near) finishPolygon()
      else if (Math.hypot(draft[draft.length - 2] - x, draft[draft.length - 1] - y) * view.s < 3) { if (draft.length >= 6) finishPolygon() } // double-click ends the shape
      else setDraft([...draft, x, y])
    } else if (e.target === e.target.getStage() || e.target.name() === 'image') onSelect?.([])
  }
  const move = (e: Konva.KonvaEventObject<PointerEvent>) => {
    if (pan.current) { const o = pan.current; setView(v => ({ ...v, x: e.evt.clientX - o.x, y: e.evt.clientY - o.y })); return }
    if (tool === 'box' && boxing.current) { const [x, y] = pos(); setDraft(d => [d[0], d[1], x, y]) }
    if (tool === 'polygon') setCursor(pos())
  }
  const up = () => {
    pan.current = null
    if (!boxing.current) return
    boxing.current = false
    const [a, b, c, d] = draft
    setDraft([])
    if (Math.abs(a - c) * view.s > 4 && Math.abs(b - d) * view.s > 4)
      onCreate?.('box', [Math.min(a, c), Math.min(b, d), Math.max(a, c), Math.max(b, d)])
  }
  // Release outside the canvas must still end a pan or a box.
  useEffect(() => { addEventListener('pointerup', up); return () => removeEventListener('pointerup', up) })

  const editable = !readOnly && tool === 'select' && !space
  const pick = (id: string, add: boolean) => onSelect?.(add ? (selected.includes(id) ? selected.filter(x => x !== id) : [...selected, id]) : [id])

  const moved = (r: Region, e: Konva.KonvaEventObject<DragEvent>) => {
    const xs = r.coords.filter((_, i) => i % 2 === 0), ys = r.coords.filter((_, i) => i % 2)
    const dx = clamp(e.target.x(), -Math.min(...xs), width - Math.max(...xs))
    const dy = clamp(e.target.y(), -Math.min(...ys), height - Math.max(...ys))
    e.target.position({ x: 0, y: 0 })
    onChange?.(r.id, r.coords.map((c, i) => r1(c + (i % 2 ? dy : dx))))
  }
  const withVertex = (r: Region, i: number, x: number, y: number) => {
    const c = [...r.coords]
    if (r.type === 'box') { c[i === 0 || i === 3 ? 0 : 2] = x; c[i < 2 ? 1 : 3] = y }
    else { c[i * 2] = x; c[i * 2 + 1] = y }
    return c
  }

  return (
    <div ref={wrap} data-testid="canvas" className="relative size-full min-h-80 touch-none overflow-hidden rounded-xl bg-gray-100"
      style={{ cursor: panning ? 'grab' : tool === 'select' ? 'default' : 'crosshair' }}>
      {failed && <p role="alert" className="absolute inset-0 grid place-items-center text-red-700">This image could not be loaded.</p>}
      <Stage ref={stage} width={size.w} height={size.h} scaleX={view.s} scaleY={view.s} x={view.x} y={view.y}
        onPointerDown={down} onPointerMove={move} onMouseDown={e => e.evt.preventDefault() /* keep focus on a label input opened by this click */}
        onWheel={e => { e.evt.preventDefault(); zoom(Math.exp(-e.evt.deltaY * 0.0015), stage.current!.getPointerPosition()!) }}>
        <Layer>
          {img && <KImage name="image" image={img} width={width} height={height} />}
          {regions.map((orig, n) => {
            const r = live?.id === orig.id ? live : orig
            const on = selected.includes(r.id), color = on ? AMBER : colorOf(r.label)
            const pts = outline(r)
            const tagX = Math.min(...r.coords.filter((_, i) => i % 2 === 0)), tagY = Math.min(...r.coords.filter((_, i) => i % 2))
            const vertices = r.type === 'point' ? [] : pts.reduce<number[][]>((a, v, i) => (i % 2 ? a[a.length - 1].push(v) : a.push([v]), a), [])
            return (
              <Group key={r.id} listening={tool === 'select' && !space}>
                <Group draggable={editable && on} onClick={e => { if (e.evt.button === 0 && !e.evt.shiftKey && on && selected.length > 1) pick(r.id, false) }} onDragEnd={e => moved(r, e)}
                  onPointerDown={e => { if (e.evt.button === 0 && (e.evt.shiftKey || !on)) pick(r.id, e.evt.shiftKey) }}>
                  {r.type === 'point'
                    ? <Circle x={r.coords[0]} y={r.coords[1]} radius={7 / view.s} fill={color} stroke="#fff" strokeWidth={2 / view.s} />
                    : <Line points={pts} closed stroke={color} strokeWidth={on ? 3 : 2} strokeScaleEnabled={false} fill={color + (on ? '30' : '18')} />}
                  {/* Full names hide neighbouring seeds in crowded images, so only a single selected one shows it there. */}
                  <Label x={tagX} y={Math.max(tagY, 20 / view.s)} scaleX={1 / view.s} scaleY={1 / view.s} offsetY={r.type === 'point' ? 32 : 20}>
                    <Tag fill={color} cornerRadius={4} />
                    <KText text={regions.length > 12 && !(on && selected.length === 1) ? `${n + 1}` : `${n + 1} ${r.label || 'no class'}`} fontSize={12} fontStyle="600" fontFamily="Inter Variable" padding={4} fill={on ? '#101828' : '#fff'} />
                  </Label>
                </Group>
                {editable && on && selected.length === 1 && vertices.map(([x, y], i) => (
                  <Circle key={i} x={x} y={y} radius={6 / view.s} hitStrokeWidth={12 / view.s} fill="#fff" stroke="#101828" strokeWidth={2 / view.s} draggable
                    onDragMove={e => setLive({ ...r, coords: withVertex(r, i, r1(clamp(e.target.x(), 0, width)), r1(clamp(e.target.y(), 0, height))) })}
                    onDragEnd={e => {
                      const c = withVertex(r, i, r1(clamp(e.target.x(), 0, width)), r1(clamp(e.target.y(), 0, height)))
                      setLive(null)
                      onChange?.(r.id, r.type === 'box' ? [Math.min(c[0], c[2]), Math.min(c[1], c[3]), Math.max(c[0], c[2]), Math.max(c[1], c[3])] : c)
                    }} />
                ))}
              </Group>
            )
          })}
          {draft.length > 0 && tool === 'box' && <Line listening={false} closed stroke={AMBER} strokeWidth={2} strokeScaleEnabled={false}
            points={[draft[0], draft[1], draft[2], draft[1], draft[2], draft[3], draft[0], draft[3]]} />}
          {draft.length > 0 && tool === 'polygon' && <>
            <Line listening={false} stroke={AMBER} strokeWidth={2} strokeScaleEnabled={false} points={[...draft, ...(cursor ?? [])]} />
            <Circle listening={false} x={draft[0]} y={draft[1]} radius={6 / view.s} fill={AMBER} />
          </>}
        </Layer>
      </Stage>
      <div className="absolute right-3 bottom-3 flex items-center rounded-lg border border-gray-300 bg-white shadow-xs">
        <button type="button" className="p-2" aria-label="Zoom out" onClick={() => zoom(1 / 1.3)}><Minus size={16} /></button>
        <span className="w-12 text-center text-xs tabular-nums">{Math.round(view.s * 100)}%</span>
        <button type="button" className="p-2" aria-label="Zoom in" onClick={() => zoom(1.3)}><Plus size={16} /></button>
        <button type="button" className="border-l border-line p-2" aria-label="Fit image" onClick={fit}><Maximize size={16} /></button>
      </div>
    </div>
  )
}
