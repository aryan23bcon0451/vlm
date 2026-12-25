import { useCallback, useEffect, useRef, useState } from 'react'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, ChevronDown, ChevronLeft, ChevronUp, CopyCheck, ChevronRight, Circle, Hand, MousePointer2, Pentagon, Redo2, ScanSearch, Send, Sparkles, Square, Trash2, Undo2, X } from 'lucide-react'
import { api, ApiError, classColor, errorText, imageUrl, useApi, type Annotation, type Detail, type Kind, type Region, type Sample, type Text } from './api'
import Canvas, { type Tool } from './Canvas'
import { freshBoxes } from './fresh'
import { shiftLinks } from './links'
import { withStandardTexts } from './standard'
import { Back, Button, Checks, Empty, LinkButton, Notice, STACK, State, StatusBadge, useMedia } from './ui'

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
  const stacked = useMedia(STACK)
  const [multi, setMulti] = useState(false)
  const [details, setDetails] = useState(false) // on small screens the lists stay folded, so the picture is large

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
        if (alive.current && e instanceof ApiError && ([0, 401, 503].includes(e.status))) timer.current = window.setTimeout(flush, 5000)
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
    const before = latest.current // read now: React may run the function below after put() has replaced it
    if (!merge) setPast(p => [...p.slice(-99), before])
    setFuture([]); put(next)
  }
  const undo = () => { if (!past.length) return; const now = latest.current; setFuture(f => [now, ...f]); setPast(past.slice(0, -1)); lastEdit.current.key = ''; put(past[past.length - 1]) }
  const redo = () => { if (!future.length) return; const now = latest.current; setPast(p => [...p, now]); setFuture(future.slice(1)); put(future[0]) }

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
    setDetails(true)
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
      setFound(added.length ? `${added.length} seeds outlined and selected. Check for missed or merged seeds. Then choose the most common class, and select each exception to correct it.`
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
      if (k === 'm') { setMulti(!multi); setTool('select') }
      const t = TOOLS.find(t => t[2].toLowerCase() === k)
      if (t) setTool(t[0])
    }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  })

  const fails = meta.checks.filter(c => c.severity === 'fail').length
  const tools = <>{TOOLS.map(([t, name, key, Icon]) => <button key={t} type="button" title={`${name} (${key})`} aria-label={name} aria-pressed={tool === t}
    onClick={() => setTool(t)} className={'grid shrink-0 place-items-center rounded-lg p-2.5 ' + (tool === t ? 'bg-brand-600 text-white' : 'hover:bg-gray-100')}><Icon size={18} /></button>)}
    <button type="button" title="Select several (M, or hold Shift)" aria-label="Select several" aria-pressed={multi} onClick={() => { setMulti(!multi); setTool('select') }}
      className={'grid shrink-0 place-items-center rounded-lg p-2.5 ' + (multi ? 'bg-amber-100 text-amber-900' : 'hover:bg-gray-100')}><CopyCheck size={18} /></button></>
  return (
    <div className="safe-bottom flex h-dvh flex-col overflow-y-auto px-2 pt-2 sm:px-4 sm:pt-4 lg:p-5">
      <header className="mb-2 flex flex-wrap items-center gap-2 lg:mb-4 lg:gap-3">
        <Button aria-label="Back to the dataset" title="Save and go back to the dataset" disabled={busy} onClick={() => leave(`/datasets/${meta.dataset_id}`)}><ArrowLeft size={16} /> <span className="max-sm:hidden">Dataset</span></Button>
        <nav aria-label="Images in this dataset" className="flex items-center gap-1.5 sm:gap-2">
          <Button className="!px-2.5" aria-label="Previous image" title="Previous image (←)" disabled={busy || !meta.previous} onClick={() => go(meta.previous)}><ChevronLeft size={18} /></Button>
          <span className="text-xs whitespace-nowrap tabular-nums">{meta.position} of {meta.total}</span>
          <Button className="!px-2.5" aria-label="Next image" title="Next image (→)" disabled={busy || !meta.next} onClick={() => go(meta.next)}><ChevronRight size={18} /></Button>
        </nav>
        <h1 className="max-w-28 truncate text-sm sm:max-w-72 sm:text-lg max-sm:order-1 short:hidden" title={meta.filename}>{meta.filename}</h1><span className={'short:hidden ' + (editable ? 'max-sm:hidden' : 'max-sm:order-1')}><StatusBadge s={meta} /></span>
        <span className="text-xs max-sm:ml-auto" role="status">{!editable ? '' : saveState === 'saved' ? 'Saved' : saveState === 'saving' ? 'Saving…' : 'Not saved'}</span>
        <div className="ml-auto flex gap-2 max-sm:order-2 max-sm:w-full max-sm:*:last:grow">
          {editable ? <>
            <Button title="Detect seeds (D)" disabled={detecting} onClick={detect}><ScanSearch size={16} /> {detecting ? 'Detecting…' : <span>Detect<span className="max-sm:hidden"> seeds</span></span>}</Button>
            <Button aria-label="Undo" title="Undo (Ctrl+Z)" disabled={!past.length} onClick={undo}><Undo2 size={16} /></Button>
            <Button aria-label="Redo" title="Redo (Ctrl+Y)" disabled={!future.length} onClick={redo}><Redo2 size={16} /></Button>
            <Button variant="primary" disabled={busy || fails > 0 || saveState !== 'saved'} title={fails ? 'Fix the failed checks first' : 'Submit and open the next image (S)'} onClick={() => act('submit')}><Send size={16} /> <span>Submit<span className="max-sm:hidden"> for review</span></span></Button>
          </> : <Button disabled={busy} onClick={() => act('reopen')}>Reopen for editing</Button>}
        </div>
      </header>
      {error && <Notice action={conflict ? <Button onClick={() => { dirty.current = false; reload() }}>Discard and reload</Button> : saveState === 'error' ? <Button onClick={flush}>Retry</Button> : undefined}>{error}</Notice>}
      {found && <p role="status" className="mb-2 flex items-center justify-between gap-3 rounded-lg border border-brand-100 bg-brand-50 px-3 py-2 text-brand-700 max-lg:text-xs lg:mb-4 lg:px-4 lg:py-3">{found}
        <button type="button" aria-label="Dismiss" className="p-1" onClick={() => setFound('')}><X size={16} /></button></p>}
      {meta.status === 'needs_fix' && meta.reject_reason && <p className="mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-amber-900 lg:mb-4 lg:px-4 lg:py-3"><b>{meta.reviewed_by || 'Reviewer'}:</b> {meta.reject_reason}</p>}
      <div className="flex min-h-0 flex-1 gap-2 stack:min-h-[26rem] stack:flex-col lg:gap-4">
        <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-2"><div className="relative min-h-0 flex-1">
          <Canvas url={imageUrl(meta.id)} width={meta.width} height={meta.height} regions={doc.regions} selected={selected} tool={tool} multi={multi} inset={editable && !stacked ? 76 : 0}
            readOnly={!editable} colorOf={l => classColor(classes, l)} onSelect={setSelected} onCreate={create} onChange={(id, coords) => setRegion(id, { coords })} />
          {editable && <div role="toolbar" aria-label="Drawing tools" className="absolute top-3 left-3 z-[1] flex max-h-[calc(100%-1.5rem)] flex-col gap-1 overflow-y-auto rounded-xl border border-line bg-white p-1.5 shadow-md stack:hidden">
            {tools}</div>}
          {editable && tool === 'select' && selected.length > 0 && <Button variant="danger" className={'absolute bottom-2 !hidden pointer-coarse:!inline-flex stack:!inline-flex sm:bottom-3 ' + (stacked ? 'left-2' : 'left-20')} onClick={() => removeRegions(selected)}><Trash2 size={16} /> Delete{selected.length > 1 && ` ${selected.length}`}</Button>}
          {tool === 'polygon' && <p className="pointer-events-none absolute top-2 w-max max-w-[95%] sm:top-3 left-1/2 -translate-x-1/2 rounded-lg bg-ink px-3 py-1.5 text-xs text-white"><span className="pointer-coarse:hidden">Click corners, then click the first one or press Enter</span><span className="hidden pointer-coarse:inline">Tap each corner, then Finish</span></p>}
        </div>
        {editable && <div role="toolbar" aria-label="Drawing tools" className="card flex justify-around p-1 side:hidden">{tools}</div>}</div>
        <aside className={'card relative min-h-0 divide-y divide-line overflow-y-auto side:w-72 side:shrink-0 lg:!w-[340px] ' + (details ? 'stack:h-[52%]' : 'stack:shrink-0')}>
          <section className="p-4 stack:p-2">
            <h2 className="mb-1 stack:sr-only">Class</h2>
            {editable && <p className="mb-3 text-xs stack:mb-1.5 stack:px-1">{selected.length ? `Sets the class of ${selected.length} selected.` : unnamed.length ? `Sets the class of the ${unnamed.length} seed${unnamed.length === 1 ? '' : 's'} without one.` : 'Pick a class, then draw. New regions get this class.'}</p>}
            <ul className="grid gap-0.5 stack:flex stack:gap-1.5 stack:overflow-x-auto stack:pb-1 pointer-coarse:[scrollbar-width:none]">{classes.map((c, i) => {
              const n = doc.regions.filter(r => r.label === c.name).length
              return <li key={c.name} className="stack:shrink-0"><button type="button" disabled={!editable} aria-pressed={active === c.name} onClick={() => pickClass(c.name)}
                className={'flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left stack:gap-2 stack:rounded-full stack:border stack:border-gray-300 stack:px-3 ' + (active === c.name ? 'bg-brand-50 font-semibold text-brand-700' : 'enabled:hover:bg-gray-50')}>
                <span className="size-2.5 shrink-0 rounded-full" style={{ background: classColor(classes, c.name) }} /><span className="flex-1 truncate text-ink">{c.name}</span>
                {n > 0 && <span className="tabular-nums">{n}</span>}
                <kbd className="w-5 rounded border pointer-coarse:hidden stack:hidden border-line bg-white text-center text-xs">{i < 10 ? (i + 1) % 10 : ''}</kbd></button></li>
            })}</ul>
          </section>
          <button type="button" aria-expanded={details} className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left font-semibold text-ink side:hidden" onClick={() => setDetails(!details)}>
            <span>{doc.regions.length} regions, {doc.texts.length} texts{fails > 0 && <span className="text-red-700"> · {fails} to fix</span>}</span>{details ? <ChevronDown size={18} /> : <ChevronUp size={18} />}</button>
          <div className={'divide-y divide-line ' + (details ? '' : 'stack:hidden')}>
          <section className="p-4">
            <h2 className="mb-3">Regions ({doc.regions.length})</h2>
            {!doc.regions.length && <p>Choose Detect seeds, or pick the box tool and draw around each seed.</p>}
            <ul className="grid max-h-60 gap-1 overflow-y-auto">
              {doc.regions.map((r, i) => {
                const on = selected.includes(r.id)
                return <li key={r.id} className={'flex items-center gap-2 rounded-md border px-2 ' + (on ? 'border-amber-400 bg-amber-50' : 'border-transparent hover:bg-gray-50')}>
                  <button type="button" aria-pressed={on} className="flex flex-1 items-center gap-2.5 py-1 text-left text-ink"
                    onClick={e => setSelected(e.shiftKey || multi ? (on ? selected.filter(x => x !== r.id) : [...selected, r.id]) : [r.id])}><span className="w-6 text-right text-xs tabular-nums text-body">{i + 1}</span>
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
          </div>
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
          : <p>{phrase ? 'Now select its region on the image.' : 'Highlight a phrase above, then select its region.'}</p>)}
      </div>}
    </div>
  )
}
