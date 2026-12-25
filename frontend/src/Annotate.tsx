import { useCallback, useEffect, useRef, useState } from 'react'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, ChevronLeft, ChevronRight, Circle, Hand, MousePointer2, Pentagon, Redo2, ScanSearch, Send, Sparkles, Square, Trash2, Undo2, X } from 'lucide-react'
import { api, ApiError, classColor, errorText, imageUrl, useApi, type Annotation, type Detail, type Kind, type Region, type Sample, type Text } from './api'
import Canvas, { type Tool } from './Canvas'
import { freshBoxes } from './fresh'
import { shiftLinks } from './links'
import { withStandardTexts } from './standard'
import { Back, Button, Checks, Empty, LinkButton, Notice, State, StatusBadge } from './ui'

export function AnnotateNext() {
  const { data, error, reload } = useApi<Sample[]>('/images')
  if (!data) return <State error={error} reload={reload} />
  const next = data.find(i => i.status === 'needs_fix') ?? data.find(i => i.status === 'todo')
  if (next) return <Navigate to={`/annotate/${next.id}`} replace />
  return <div className="grid justify-items-start gap-4 p-5 *:last:w-full lg:p-8"><Back /><Empty title={data.length ? 'Every image is annotated' : 'No images yet'}>
    <LinkButton to={data.length ? '/review' : '/datasets'} variant="primary">{data.length ? 'Go to review' : 'Import images'}</LinkButton></Empty></div>
}

export function AnnotatePage() {
  const { id } = useParams()
  const { data, error, reload } = useApi<Detail>(`/images/${id}`)
  if (!data) return <State error={error} reload={reload} />
  return <Editor key={`${data.id}:${data.revision}`} initial={data} reload={reload} />
}

const TOOLS: [Tool, string, string, typeof Square][] = [
  ['select', 'Select', 'V', MousePointer2], ['box', 'Box', 'B', Square], ['polygon', 'Polygon', 'P', Pentagon],
  ['point', 'Point', 'O', Circle], ['pan', 'Move view', 'H', Hand],
]
const KINDS: Record<Kind, { name: string; hint: string }> = {
  referring: { name: 'Referring', hint: 'the mouldy seed near the top left' },
  caption: { name: 'Caption', hint: 'Wheat seeds with two broken ones and a small stone.' },
  qa: { name: 'Q&A', hint: 'How many broken seeds are there?' },
  negative: { name: 'Not present', hint: 'weed seeds' },
}
const STANDARD = 'seedground.standard'
const uid = () => crypto.randomUUID().slice(0, 8)

function Editor({ initial, reload }: { initial: Detail; reload: () => void }) {
  const nav = useNavigate()
  const [meta, setMeta] = useState(initial)
  const [doc, setDoc] = useState<Annotation>(initial.annotation)
  const [past, setPast] = useState<Annotation[]>([])
  const [future, setFuture] = useState<Annotation[]>([])
  const [tool, setTool] = useState<Tool>('select')
  const [selected, setSelected] = useState<string[]>([])
  const [error, setError] = useState('')
  const [saveState, setSaveState] = useState<'saved' | 'saving' | 'error'>('saved')
  const [conflict, setConflict] = useState(false)
  const [busy, setBusy] = useState(false)
  const editable = meta.status === 'todo' || meta.status === 'needs_fix'

  // --- saving: one request at a time, always sending the newest document
  const latest = useRef(doc), dirty = useRef(false), rev = useRef(initial.revision)
  const running = useRef<Promise<boolean> | null>(null), timer = useRef(0), alive = useRef(true)
  const flush = useCallback((): Promise<boolean> => {
    clearTimeout(timer.current)
    running.current ??= (async () => {
      try {
        while (dirty.current) {
          dirty.current = false
          const d = await api<Detail>(`/images/${initial.id}/annotation`, 'PUT', { revision: rev.current, annotation: latest.current })
          rev.current = d.revision
          if (alive.current) setMeta(d)
        }
        if (alive.current) { setSaveState('saved'); setError('') }
        return true
      } catch (e) {
        dirty.current = true
        // Keep trying while the connection is down.
        if (alive.current && e instanceof ApiError && (e.status === 0 || e.status === 503)) timer.current = window.setTimeout(flush, 5000)
        if (alive.current) { setSaveState('error'); setError(errorText(e)); setConflict(e instanceof ApiError && e.status === 409) }
        return false
      } finally { running.current = null }
    })()
    return running.current
  }, [initial.id])
  useEffect(() => {
    alive.current = true
    const guard = (e: BeforeUnloadEvent) => { if (dirty.current || running.current) { void flush(); e.preventDefault() } }
    addEventListener('beforeunload', guard)
    return () => { alive.current = false; removeEventListener('beforeunload', guard); void flush() }
  }, [flush])

  const put = (next: Annotation) => {
    latest.current = next; dirty.current = true
    setDoc(next); setSaveState('saving')
    clearTimeout(timer.current)
    timer.current = window.setTimeout(flush, 600)
  }
  const lastEdit = useRef({ key: '', at: 0 })
  const edit = (next: Annotation, key = '') => {
    if (!editable) return
    const now = Date.now(), merge = key && lastEdit.current.key === key && now - lastEdit.current.at < 1200
    lastEdit.current = { key, at: now }
    if (!merge) setPast(p => [...p.slice(-99), latest.current])
    setFuture([]); put(next)
  }
  const undo = () => { if (!past.length) return; setFuture(f => [latest.current, ...f]); setPast(past.slice(0, -1)); lastEdit.current.key = ''; put(past[past.length - 1]) }
  const redo = () => { if (!future.length) return; setPast(p => [...p, latest.current]); setFuture(future.slice(1)); put(future[0]) }

  // --- edits
  const classes = meta.classes
  const [active, setActive] = useState('') // class given to newly drawn regions
  const [standard, setStandard] = useState(localStorage.getItem(STANDARD) !== 'off')
  // Keeps the standard texts in step with the outlines, once every seed has a class.
  const withTexts = (d: Annotation) => (standard && d.regions.length && d.regions.every(r => r.label) ? withStandardTexts(d, classes, uid, meta.id) : d)
  const unnamed = doc.regions.filter(r => !r.label).map(r => r.id)
  const targets = selected.length ? selected : unnamed // with nothing selected, a class goes to every seed still without one
  const pickClass = (name: string) => {
    setActive(name)
    if (doc.regions.some(r => targets.includes(r.id) && r.label !== name))
      edit(withTexts({ ...doc, regions: doc.regions.map(r => (targets.includes(r.id) ? { ...r, label: name } : r)) }))
  }
  const create = (type: Region['type'], coords: number[]) => {
    const id = uid()
    edit(withTexts({ ...doc, regions: [...doc.regions, { id, type, label: active, coords }] }))
    setSelected([id]) // the tool stays on, so the next seed can be drawn straight away
  }
  const setRegion = (id: string, patch: Partial<Region>) => edit({ ...doc, regions: doc.regions.map(r => (r.id === id ? { ...r, ...patch } : r)) })
  const removeRegions = (ids: string[]) => {
    const keep = (xs: string[]) => xs.filter(x => !ids.includes(x))
    edit(withTexts({
      regions: doc.regions.filter(r => !ids.includes(r.id)),
      texts: doc.texts.map(t => ({ ...t, region_ids: keep(t.region_ids), links: t.links.map(l => ({ ...l, region_ids: keep(l.region_ids) })).filter(l => l.region_ids.length) })),
    }))
    setSelected([])
  }
  const setText = (id: string, patch: Partial<Text>, key?: string) => edit({ ...doc, texts: doc.texts.map(t => (t.id === id ? { ...t, ...patch } : t)) }, key)
  const addText = (kind: Kind) => {
    const id = uid()
    edit({ ...doc, texts: [...doc.texts, { id, kind, text: '', answer: '', region_ids: kind === 'referring' || kind === 'qa' ? selected : [], links: [] }] })
    setTimeout(() => document.getElementById('text-' + id)?.focus())
  }

  const [detecting, setDetecting] = useState(false)
  const [found, setFound] = useState('')
  const detect = async () => {
    setDetecting(true); setFound(''); setError('')
    try {
      const { boxes } = await api<{ boxes: number[][] }>(`/images/${meta.id}/detect`, 'POST')
      if (!alive.current) return
      const now = latest.current, fresh = freshBoxes(boxes, now.regions) // the document may have changed while waiting
      const added: Region[] = fresh.map(coords => ({ id: uid(), type: 'box', label: '', coords }))
      if (added.length) {
        edit({ ...now, regions: [...now.regions, ...added] })
        setSelected(added.map(r => r.id)); setTool('select')
      }
      setFound(added.length ? `${added.length} seeds outlined and selected. Check for missed or merged seeds. Then press the number of the most common class, and click each exception to correct it.`
        : boxes.length ? 'No new seeds found. Everything detected is already outlined.' : 'No seeds found. Detection needs seeds that stand out from a plain background.')
    } catch (e) { if (alive.current) setError(errorText(e)) }
    if (alive.current) setDetecting(false)
  }

  const act = async (action: 'submit' | 'reopen') => {
    if (busy) return
    setBusy(true)
    if (await flush()) {
      try {
        const d = await api<Detail>(`/images/${meta.id}/action`, 'POST', { action, revision: rev.current })
        if (action === 'submit') return nav(d.next_open ? `/annotate/${d.next_open}` : `/datasets/${d.dataset_id}`)
        rev.current = d.revision; setMeta(d)
      } catch (e) { setError(errorText(e)) }
    }
    setBusy(false)
  }

  // Saves first, and stays here if that fails so no work is lost.
  const leave = async (path: string) => {
    if (busy) return
    setBusy(true)
    if (await flush()) nav(path)
    else setBusy(false)
  }
  const go = (id: number | null) => id && leave(`/annotate/${id}`)

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest?.('input,textarea,select')) return
      const k = e.key.toLowerCase()
      if ((e.ctrlKey || e.metaKey) && (k === 'z' || k === 'y')) { e.preventDefault(); if (editable) (k === 'y' || e.shiftKey ? redo : undo)(); return }
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if ((k === 'arrowleft' || k === 'arrowright') && !e.shiftKey) { e.preventDefault(); if (!e.repeat) void go(k === 'arrowleft' ? meta.previous : meta.next); return }
      if (!editable) return
      if ((k === 'delete' || k === 'backspace') && selected.length) { e.preventDefault(); removeRegions(selected) }
      if (/^[0-9]$/.test(k)) { const c = classes[(Number(k) + 9) % 10]; if (c) pickClass(c.name) }
      if (k === 'd' && !detecting) void detect()
      if (k === 's') void act('submit')
      const t = TOOLS.find(t => t[2].toLowerCase() === k)
      if (t) setTool(t[0])
    }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  })

  const fails = meta.checks.filter(c => c.severity === 'fail').length
  return (
    <div className="flex min-h-screen flex-col p-4 lg:h-screen lg:p-5">
      <header className="mb-4 flex flex-wrap items-center gap-3">
        <Button aria-label="Back to the dataset" title="Save and go back to the dataset" disabled={busy} onClick={() => leave(`/datasets/${meta.dataset_id}`)}><ArrowLeft size={16} /> Dataset</Button>
        <nav aria-label="Images in this dataset" className="flex items-center gap-2">
          <Button className="!px-2.5" aria-label="Previous image" title="Previous image (←)" disabled={busy || !meta.previous} onClick={() => go(meta.previous)}><ChevronLeft size={18} /></Button>
          <span className="text-xs whitespace-nowrap tabular-nums">{meta.position} of {meta.total}</span>
          <Button className="!px-2.5" aria-label="Next image" title="Next image (→)" disabled={busy || !meta.next} onClick={() => go(meta.next)}><ChevronRight size={18} /></Button>
        </nav>
        <h1 className="text-lg">{meta.filename}</h1><StatusBadge s={meta} />
        <span className="text-xs" role="status">{!editable ? '' : saveState === 'saved' ? 'Saved' : saveState === 'saving' ? 'Saving…' : 'Not saved'}</span>
        <div className="ml-auto flex gap-2">
          {editable ? <>
            <Button title="Detect seeds (D)" disabled={detecting} onClick={detect}><ScanSearch size={16} /> {detecting ? 'Detecting…' : 'Detect seeds'}</Button>
            <Button aria-label="Undo" title="Undo (Ctrl+Z)" disabled={!past.length} onClick={undo}><Undo2 size={16} /></Button>
            <Button aria-label="Redo" title="Redo (Ctrl+Y)" disabled={!future.length} onClick={redo}><Redo2 size={16} /></Button>
            <Button variant="primary" disabled={busy || fails > 0 || saveState !== 'saved'} title={fails ? 'Fix the failed checks first' : 'Submit and open the next image (S)'} onClick={() => act('submit')}><Send size={16} /> Submit for review</Button>
          </> : <Button disabled={busy} onClick={() => act('reopen')}>Reopen for editing</Button>}
        </div>
      </header>
      {error && <Notice action={conflict ? <Button onClick={() => { dirty.current = false; reload() }}>Discard and reload</Button> : saveState === 'error' ? <Button onClick={flush}>Retry</Button> : undefined}>{error}</Notice>}
      {found && <p role="status" className="mb-4 flex items-center justify-between gap-3 rounded-lg border border-brand-100 bg-brand-50 px-4 py-3 text-brand-700">{found}
        <button type="button" aria-label="Dismiss" className="p-1" onClick={() => setFound('')}><X size={16} /></button></p>}
      {meta.status === 'needs_fix' && meta.reject_reason && <p className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-amber-900"><b>{meta.reviewed_by || 'Reviewer'}:</b> {meta.reject_reason}</p>}
      <div className="grid min-h-0 flex-1 gap-4 lg:grid-cols-[1fr_340px] lg:grid-rows-[minmax(0,1fr)]">
        <div className="relative h-[60vh] min-h-0 lg:h-auto">
          <Canvas url={imageUrl(meta.id)} width={meta.width} height={meta.height} regions={doc.regions} selected={selected} tool={tool}
            readOnly={!editable} colorOf={l => classColor(classes, l)} onSelect={setSelected} onCreate={create} onChange={(id, coords) => setRegion(id, { coords })} />
          {editable && <div role="toolbar" aria-label="Drawing tools" className="absolute top-3 left-3 flex flex-col gap-1 rounded-xl border border-line bg-white p-1.5 shadow-md">
            {TOOLS.map(([t, name, key, Icon]) => <button key={t} type="button" title={`${name} (${key})`} aria-label={name} aria-pressed={tool === t}
              onClick={() => setTool(t)} className={'rounded-lg p-2.5 ' + (tool === t ? 'bg-brand-600 text-white' : 'hover:bg-gray-100')}><Icon size={18} /></button>)}
          </div>}
          {tool === 'polygon' && <p className="pointer-events-none absolute top-3 left-1/2 -translate-x-1/2 rounded-lg bg-ink px-3 py-1.5 text-xs text-white">Click corners, then click the first one or press Enter</p>}
        </div>
        <aside className="card relative min-h-0 divide-y divide-line overflow-y-auto">
          <section className="p-4">
            <h2 className="mb-1">Class</h2>
            {editable && <p className="mb-3 text-xs">{selected.length ? `Sets the class of ${selected.length} selected.` : unnamed.length ? `Sets the class of the ${unnamed.length} seed${unnamed.length === 1 ? '' : 's'} without one.` : 'Pick a class, then draw. New regions get this class.'}</p>}
            <ul className="grid gap-0.5">{classes.map((c, i) => {
              const n = doc.regions.filter(r => r.label === c.name).length
              return <li key={c.name}><button type="button" disabled={!editable} aria-pressed={active === c.name} onClick={() => pickClass(c.name)}
                className={'flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left ' + (active === c.name ? 'bg-brand-50 font-semibold text-brand-700' : 'enabled:hover:bg-gray-50')}>
                <span className="size-2.5 shrink-0 rounded-full" style={{ background: classColor(classes, c.name) }} /><span className="flex-1 truncate text-ink">{c.name}</span>
                {n > 0 && <span className="tabular-nums">{n}</span>}
                <kbd className="w-5 rounded border border-line bg-white text-center text-xs">{i < 10 ? (i + 1) % 10 : ''}</kbd></button></li>
            })}</ul>
          </section>
          <section className="p-4">
            <h2 className="mb-3">Regions ({doc.regions.length})</h2>
            {!doc.regions.length && <p>Click Detect seeds, or pick the box tool (B) and draw around each seed.</p>}
            <ul className="grid max-h-60 gap-1 overflow-y-auto">
              {doc.regions.map((r, i) => {
                const on = selected.includes(r.id)
                return <li key={r.id} className={'flex items-center gap-2 rounded-md border px-2 ' + (on ? 'border-amber-400 bg-amber-50' : 'border-transparent hover:bg-gray-50')}>
                  <button type="button" aria-pressed={on} className="flex flex-1 items-center gap-2.5 py-1 text-left text-ink"
                    onClick={e => setSelected(e.shiftKey ? (on ? selected.filter(x => x !== r.id) : [...selected, r.id]) : [r.id])}><span className="w-6 text-right text-xs tabular-nums text-body">{i + 1}</span>
                    <span className="size-2.5 rounded-full" style={{ background: classColor(classes, r.label) }} />{r.label || <span className="text-red-700">No class</span>}</button>
                  {editable && <button type="button" aria-label={`Delete region ${i + 1}`} className="p-1 hover:text-red-600" onClick={() => removeRegions([r.id])}><Trash2 size={15} /></button>}
                </li>
              })}
            </ul>
          </section>
          <section className="p-4">
            <h2 className="mb-3">Grounded text ({doc.texts.length})</h2>
            {editable && <label className="mb-3 flex items-start gap-2 text-xs"><input type="checkbox" className="mt-0.5" checked={standard} onChange={e => { setStandard(e.target.checked); localStorage.setItem(STANDARD, e.target.checked ? 'on' : 'off') }} />
              Write the standard texts for me when classes change</label>}
            {editable && !standard && doc.regions.some(r => r.label) && <Button className="mb-3 w-full" title="One description and count per class, plus two absent classes. Replaces earlier standard texts."
              onClick={() => edit(withStandardTexts(doc, classes, uid, meta.id))}><Sparkles size={16} /> Write standard texts</Button>}
            {editable && <div className="mb-3 flex flex-wrap gap-1.5">{(Object.keys(KINDS) as Kind[]).map(k =>
              <button key={k} type="button" className="rounded-full border border-gray-300 px-2.5 py-1 text-xs font-medium hover:bg-gray-50" onClick={() => addText(k)}>+ {KINDS[k].name}</button>)}</div>}
            <div className="grid gap-3">{doc.texts.map(t => <TextCard key={t.id} t={t} regions={doc.regions} selected={selected} editable={editable}
              onSelect={setSelected} onChange={(p, key) => setText(t.id, p, key)} onDelete={() => edit({ ...doc, texts: doc.texts.filter(x => x.id !== t.id) })} />)}</div>
          </section>
          <section className="p-4">
            <h2 className="mb-3">Checks</h2>
            <Checks checks={meta.checks} onPick={ref => doc.regions.some(r => r.id === ref) ? setSelected([ref]) : document.getElementById('text-' + ref)?.focus()} />
          </section>
        </aside>
      </div>
    </div>
  )
}

function TextCard({ t, regions, selected, editable, onSelect, onChange, onDelete }: {
  t: Text; regions: Region[]; selected: string[]; editable: boolean
  onSelect: (ids: string[]) => void; onChange: (p: Partial<Text>, key?: string) => void; onDelete: () => void
}) {
  const [span, setSpan] = useState<[number, number]>([0, 0])
  const name = (id: string) => { const i = regions.findIndex(r => r.id === id); return i < 0 ? 'deleted' : `${i + 1} ${regions[i].label || 'no class'}` }
  // Trim spaces picked up by a double-click selection.
  const raw = t.text.slice(...span), start = span[0] + raw.length - raw.trimStart().length, phrase = raw.trim()
  const link = () => {
    const end = start + phrase.length
    onChange({ links: [...t.links.filter(l => l.end <= start || l.start >= end), { start, end, region_ids: selected }].sort((a, b) => a.start - b.start) })
    setSpan([0, 0])
  }
  return (
    <div className="rounded-lg border border-line p-3">
      <div className="mb-2 flex items-center justify-between text-xs font-semibold text-brand-700">{KINDS[t.kind].name}
        {editable && <button type="button" aria-label={`Delete ${KINDS[t.kind].name} text`} className="p-1 text-body hover:text-red-600" onClick={onDelete}><Trash2 size={14} /></button>}</div>
      <textarea id={'text-' + t.id} rows={2} maxLength={4000} className="field resize-y" disabled={!editable} aria-label={KINDS[t.kind].name + ' text'} placeholder={KINDS[t.kind].hint} value={t.text}
        onSelect={e => setSpan([e.currentTarget.selectionStart, e.currentTarget.selectionEnd])}
        onChange={e => onChange({ text: e.target.value, links: shiftLinks(t.text, e.target.value, t.links) }, 'text' + t.id)} />
      {t.kind === 'qa' && <input className="field mt-2" maxLength={4000} aria-label="Answer" placeholder="Answer" disabled={!editable} value={t.answer} onChange={e => onChange({ answer: e.target.value }, 'answer' + t.id)} />}
      {(t.kind === 'referring' || t.kind === 'qa') && <div className="mt-2">
        <p className="mb-1.5 text-xs">{t.kind === 'qa' ? 'Evidence regions' : 'Refers to'}</p>
        <div className="flex max-h-28 flex-wrap gap-1.5 overflow-y-auto">{regions.map(r => {
          const on = t.region_ids.includes(r.id)
          return <button key={r.id} type="button" aria-pressed={on} disabled={!editable} onClick={() => { onChange({ region_ids: on ? t.region_ids.filter(x => x !== r.id) : [...t.region_ids, r.id] }); onSelect([r.id]) }}
            className={'rounded-full border px-2 py-0.5 text-xs ' + (on ? 'border-brand-600 bg-brand-600 text-white' : 'border-gray-300 hover:bg-gray-50')}>{name(r.id)}</button>
        })}{!regions.length && <span className="text-xs">Draw a region first.</span>}</div>
      </div>}
      {t.kind === 'caption' && <div className="mt-2 grid gap-1.5 text-xs">
        {t.links.map((l, i) => <div key={i} className="flex items-center gap-1.5">
          <button type="button" className="text-left hover:underline" onClick={() => onSelect(l.region_ids)}><b className="text-ink">{t.text.slice(l.start, l.end)}</b> → {l.region_ids.map(name).join(', ')}</button>
          {editable && <button type="button" aria-label={`Unlink ${t.text.slice(l.start, l.end)}`} className="p-0.5 hover:text-red-600" onClick={() => onChange({ links: t.links.filter(x => x !== l) })}><X size={13} /></button>}</div>)}
        {editable && (phrase && selected.length
          ? <Button className="justify-self-start !px-2.5 !py-1 text-xs" onClick={link}>Link “{phrase.length > 24 ? phrase.slice(0, 23) + '…' : phrase}” → {selected.map(name).join(', ')}</Button>
          : <p>{phrase ? 'Now click its region on the image.' : 'Highlight a phrase above, then click its region.'}</p>)}
      </div>}
    </div>
  )
}
