import { useEffect, useRef, useState } from 'react'
import { ScanSearch, Split, Trash2 } from 'lucide-react'
import { api, errorText, isAdmin, useApi, type Dataset, type Sample, type Splits } from './api'
import { Button, Notice } from './ui'

/** Warns while a training export could not hold any validation or test images, and offers the fix when file names give one. */
export function LotAdvice({ ds, version, onChanged }: { ds: Dataset; version: number; onChanged: () => void }) {
  const { data, reload } = useApi<Splits>(`/datasets/${ds.id}/splits`)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  useEffect(reload, [version, reload])
  if (!data || data.images < 10 || (data.val && data.test)) return null
  const fix = async () => {
    setBusy(true); setProblem('')
    try { await api(`/datasets/${ds.id}/lots`, 'POST', {}); reload(); onChanged() } catch (e) { setProblem(errorText(e)) }
    setBusy(false)
  }
  return <div role="status" className="mb-5 flex flex-wrap items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-amber-900">
    <Split size={18} className="shrink-0" />
    <p className="min-w-60 flex-1"><b>These images cannot be divided into training and test data yet.</b> {data.lots === 1 ? 'They all share one lot, and a lot is never divided.' : 'There are too few separate lots.'}
      {data.name_lots > 0 && ` The file names point to ${data.name_lots} different seeds. Using those as lots keeps photos of one seed together.`}{problem && <span className="block text-red-700">{problem}</span>}</p>
    {data.name_lots > 0 && <Button disabled={busy} onClick={fix}>{busy ? 'Changing…' : 'Use file names as lots'}</Button>}
  </div>
}

/** Outlines every image nobody has started, a few at a time so it can be stopped. */
export function BulkDetect({ ds, waiting, onDone }: { ds: Dataset; waiting: number; onDone: () => void }) {
  const [label, setLabel] = useState('')
  const [run, setRun] = useState<{ done: number; skipped: number; active: boolean }>()
  const [problem, setProblem] = useState('')
  const stop = useRef(false)
  useEffect(() => { stop.current = false; return () => { stop.current = true } }, [])
  if (!waiting && !run) return null
  const start = async () => {
    stop.current = false; setProblem('')
    let done = 0, skipped = 0, after: number | null = 0
    setRun({ done, skipped, active: true })
    try {
      while (after !== null && !stop.current) {
        const r: { outlined: number; skipped: number; next: number | null } = await api(`/datasets/${ds.id}/detect`, 'POST', { after, label })
        done += r.outlined; skipped += r.skipped; after = r.next
        setRun({ done, skipped, active: true })
      }
    } catch (e) { setProblem(errorText(e)) }
    setRun({ done, skipped, active: false }); onDone()
  }
  return <section className="card mb-5 flex flex-wrap items-end gap-3 p-4">
    <div className="min-w-60 flex-1"><h2 className="mb-1">Outline seeds automatically</h2>
      <p role="status">{run ? `${run.done} image${run.done === 1 ? '' : 's'} outlined${run.skipped ? `, ${run.skipped} left for you to draw by hand` : ''}${run.active ? '…' : '. Check each one before submitting.'}`
        : `Draws boxes on the ${waiting} image${waiting === 1 ? '' : 's'} nobody has started. You then only check them and choose the class.`}</p>
      {problem && <p role="alert" className="text-red-700">{problem}</p>}</div>
    {!run?.active && waiting > 0 && <label className="grid gap-1.5 text-xs font-medium text-ink max-sm:grow">Class for every seed<select className="field font-normal sm:!w-48" value={label} onChange={e => setLabel(e.target.value)}>
      <option value="">Choose later (safest)</option>{ds.classes.map(c => <option key={c.name}>{c.name}</option>)}</select></label>}
    {run?.active ? <Button onClick={() => { stop.current = true }}>Stop</Button> : waiting > 0 && <Button variant="primary" onClick={start}><ScanSearch size={16} /> Outline {waiting}</Button>}
  </section>
}

/** Actions for the ticked images. Deleting asks once more, because it cannot be undone. */
export function SelectionBar({ ds, picked, shown, onPick, onChanged, onClose }: {
  ds: Dataset; picked: Set<number>; shown: Sample[]; onPick: (ids: Set<number>) => void; onChanged: () => void; onClose: () => void
}) {
  const [lot, setLot] = useState('')
  const [sure, setSure] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  useEffect(() => setSure(false), [picked])
  const act = async (path: string, body: object) => {
    setBusy(true); setProblem('')
    try { await api(path, 'POST', body); onPick(new Set()); onChanged() } catch (e) { setProblem(errorText(e)) }
    setBusy(false)
  }
  const ids = [...picked], gold = shown.filter(s => picked.has(s.id) && s.status === 'gold').length
  return <div className="card sticky top-3 z-10 mb-4 p-3 shadow-md">
    {problem && <Notice>{problem}</Notice>}
    <div className="flex flex-wrap items-center gap-2">
      <b className="mr-1 text-ink" role="status">{ids.length} selected</b>
      <Button onClick={() => onPick(new Set(ids.length === shown.length ? [] : shown.map(s => s.id)))}>{ids.length === shown.length ? 'Select none' : `Select all ${shown.length}`}</Button>
      <form className="flex min-w-0 gap-2" onSubmit={e => { e.preventDefault(); void act(`/datasets/${ds.id}/lots`, { ids, lot }) }}>
        <input className="field min-w-0 sm:!w-40" aria-label="Seed lot for the selected images" placeholder="Seed lot" maxLength={80} value={lot} onChange={e => setLot(e.target.value)} />
        <Button type="submit" disabled={busy || !ids.length}>Set lot</Button></form>
      {sure ? <span className="flex flex-wrap items-center gap-2 text-red-700">Delete {ids.length} image{ids.length === 1 ? '' : 's'}{gold > 0 && `, ${gold} of them Gold`}, with all outlines and texts? This cannot be undone.
        <Button variant="danger" disabled={busy} onClick={() => act('/images/delete', { ids })}>{busy ? 'Deleting…' : 'Delete for good'}</Button><Button onClick={() => setSure(false)}>Cancel</Button></span>
        : isAdmin() && <Button variant="danger" disabled={!ids.length} onClick={() => setSure(true)}><Trash2 size={16} /> Delete</Button>}
      <Button className="ml-auto" onClick={onClose}>Done</Button>
    </div>
  </div>
}

export function DeleteDataset({ ds, onDeleted }: { ds: Dataset; onDeleted: () => void }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  if (!isAdmin()) return null
  if (!open) return <div className="mt-10 border-t border-line pt-5"><Button variant="danger" onClick={() => setOpen(true)}><Trash2 size={16} /> Delete dataset</Button></div>
  return <form className="card mt-10 grid gap-3 border-red-200 p-5" onSubmit={async e => {
    e.preventDefault(); setBusy(true); setProblem('')
    try { await api(`/datasets/${ds.id}/delete`, 'POST', { name }); onDeleted() } catch (e) { setProblem(errorText(e)); setBusy(false) }
  }}>
    {problem && <Notice>{problem}</Notice>}
    <h2>Delete this dataset for good?</h2>
    <p>This removes its {ds.total} images, every outline, text and history entry, its releases, and the copies in Supabase Storage. It cannot be undone.</p>
    <label className="grid max-w-sm gap-1.5 font-medium text-ink">Type “{ds.name}” to confirm<input autoFocus className="field font-normal" value={name} onChange={e => setName(e.target.value)} /></label>
    <div className="flex gap-2"><Button type="submit" variant="danger" disabled={busy || name !== ds.name}>{busy ? 'Deleting…' : 'Delete dataset'}</Button><Button onClick={() => setOpen(false)}>Cancel</Button></div>
  </form>
}
