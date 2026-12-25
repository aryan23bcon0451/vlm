import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Camera, CheckSquare, Download, ImageIcon, ListChecks, PenTool, Plus, Tags, Upload } from 'lucide-react'
import { api, errorText, imageUrl, useApi, type Dataset, type Sample, type Status } from './api'
import { Classes } from './Classes'
import { BulkDetect, DeleteDataset, LotAdvice, SelectionBar } from './Manage'
import { Back, Button, Empty, LinkButton, Notice, Page, Progress, State, STATUS, StatusBadge } from './ui'

export function SampleButton({ onError }: { onError: (e: string) => void }) {
  const nav = useNavigate()
  const [busy, setBusy] = useState(false)
  return <Button disabled={busy} onClick={async () => {
    setBusy(true)
    try { nav(`/datasets/${(await api<{ id: number }>('/sample', 'POST')).id}`) } catch (e) { onError(errorText(e)); setBusy(false) }
  }}>{busy ? 'Loading…' : 'Load sample data'}</Button>
}

export function Datasets() {
  const [params] = useSearchParams()
  const q = params.get('q') ?? ''
  const { data, error, reload } = useApi<Dataset[]>('/datasets')
  const nav = useNavigate()
  const [name, setName] = useState<string | null>(null)
  const [crop, setCrop] = useState('')
  const [problem, setProblem] = useState('')
  if (q) return <SearchResults q={q} />
  if (!data) return <State error={error} reload={reload} />
  const create = async (e: React.FormEvent) => {
    e.preventDefault()
    try { nav(`/datasets/${(await api<{ id: number }>('/datasets', 'POST', { name, crop })).id}`) } catch (e) { setProblem(errorText(e)) }
  }
  return (
    <Page title="Datasets" actions={<Button variant="primary" onClick={() => setName('')}><Plus size={16} /> New dataset</Button>}>
      {problem && <Notice>{problem}</Notice>}
      {name !== null && <form onSubmit={create} className="card mb-5 flex flex-wrap items-end gap-3 p-5">
        <label className="grid min-w-56 flex-1 gap-1.5 font-medium text-ink">Dataset name<input autoFocus required maxLength={80} className="field font-normal" value={name} onChange={e => setName(e.target.value)} /></label>
        <label className="grid w-full gap-1.5 sm:w-48 font-medium text-ink">Crop<input list="crops" maxLength={60} placeholder="Wheat" className="field font-normal" value={crop} onChange={e => setCrop(e.target.value)} />
          <datalist id="crops">{['Wheat', 'Rice', 'Maize', 'Soybean', 'Barley', 'Chickpea', 'Cotton', 'Sunflower'].map(c => <option key={c} value={c} />)}</datalist></label>
        <Button type="submit" variant="primary">Create</Button><Button onClick={() => setName(null)}>Cancel</Button></form>}
      {!data.length && name === null && <Empty title="No datasets yet"><p>Create one and import images, or load nine drawn wheat samples to try the workflow.</p><SampleButton onError={setProblem} /></Empty>}
      <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
        {data.map(d => <Link key={d.id} to={`/datasets/${d.id}`} className="card overflow-hidden transition-shadow hover:shadow-md">
          {d.cover ? <img src={imageUrl(d.cover)} alt="" className="h-36 w-full object-cover" /> : <div className="grid h-36 place-items-center bg-gray-100"><ImageIcon className="text-gray-400" /></div>}
          <div className="p-4"><h2 className="text-base">{d.name}</h2><p className="mb-3 text-xs">{d.crop || 'Crop not set'}</p><Progress label={`${d.name}: gold`} value={d.total ? (d.counts.gold ?? 0) / d.total : 0} />
            <p className="mt-2 text-xs">{d.counts.gold ?? 0} of {d.total} images are Gold</p></div></Link>)}
      </div>
    </Page>
  )
}

function SearchResults({ q }: { q: string }) {
  const { data, error, reload } = useApi<Sample[]>(`/images?q=${encodeURIComponent(q)}`)
  if (!data) return <State error={error} reload={reload} />
  return <Page title={`Results for “${q}”`} back={<Back to="/datasets" label="Datasets" />}>{data.length ? <Grid items={data} /> : <Empty title="No file name, lot, class or text matches" />}</Page>
}

const STEP = 120 // cards drawn at once, so datasets with thousands of images stay quick
function Grid({ items, picked, onPick }: { items: Sample[]; picked?: Set<number>; onPick?: (ids: Set<number>) => void }) {
  const [limit, setLimit] = useState(STEP)
  const last = useRef<number | null>(null)
  const toggle = (i: number, range: boolean) => {
    const next = new Set(picked), on = !next.has(items[i].id)
    const [a, b] = range && last.current !== null ? [Math.min(last.current, i), Math.max(last.current, i)] : [i, i]
    for (let k = a; k <= b; k++) if (on) next.add(items[k].id); else next.delete(items[k].id)
    last.current = i; onPick!(next)
  }
  return <><ul className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3 lg:grid-cols-4">{items.slice(0, limit).map((s, i) => <li key={s.id} className="relative">
    {picked && <button type="button" role="checkbox" aria-checked={picked.has(s.id)} aria-label={`Select ${s.filename}`} onClick={e => toggle(i, e.shiftKey)}
      className={'absolute inset-0 z-[1] rounded-xl border-2 ' + (picked.has(s.id) ? 'border-brand-600 bg-brand-600/15' : 'border-transparent hover:border-gray-300')}>
      <span className={'absolute top-2 left-2 grid size-6 place-items-center rounded border-2 border-white shadow ' + (picked.has(s.id) ? 'bg-brand-600 text-white' : 'bg-white/80')}>{picked.has(s.id) && '✓'}</span></button>}
    <Link tabIndex={picked ? -1 : undefined} to={s.status === 'in_review' ? `/review/${s.id}?dataset=${s.dataset_id}` : `/annotate/${s.id}`} className="card block overflow-hidden transition-shadow hover:shadow-md">
      <img loading="lazy" src={imageUrl(s.id)} alt="" className="h-28 w-full object-cover sm:h-32" />
      <div className="p-2.5 sm:p-3"><p className="mb-2 truncate font-medium text-ink" title={s.filename}>{s.filename}{s.lot && <span className="font-normal text-body"> · {s.lot}</span>}</p>
        <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1"><StatusBadge s={s} /><span className="text-xs">{s.score === null ? 'Not started' : `Score ${s.score}`}</span></div></div></Link></li>)}</ul>
    {items.length > limit && <div className="mt-5 text-center"><p className="mb-2 text-xs">Showing {limit} of {items.length}</p><Button onClick={() => setLimit(limit + STEP)}>Show more</Button></div>}</>
}

export function DatasetPage() {
  const { id } = useParams()
  const list = useApi<Dataset[]>('/datasets')
  const images = useApi<Sample[]>(`/images?dataset_id=${id}`)
  const [filter, setFilter] = useState<Status | ''>('')
  const [source, setSource] = useState('')
  const [licence, setLicence] = useState('')
  const [lot, setLot] = useState('')
  const [open, setOpen] = useState(false)
  const [classesOpen, setClassesOpen] = useState(false)
  const [progress, setProgress] = useState('')
  const [skipped, setSkipped] = useState<{ filename: string; reason: string }[]>([])
  const [problem, setProblem] = useState('')
  const input = useRef<HTMLInputElement>(null), camera = useRef<HTMLInputElement>(null)
  const nav = useNavigate()
  const [picked, setPicked] = useState<Set<number>>()
  const [version, setVersion] = useState(0) // changes when images or lots did
  useEffect(() => setPicked(p => p && new Set()), [filter])
  if (!list.data || !images.data) return <State error={list.error ?? images.error} reload={() => { list.reload(); images.reload() }} />
  const ds = list.data.find(d => d.id === Number(id))
  if (!ds) return <Page title="Dataset not found" back={<Back to="/datasets" label="Datasets" />}>{null}</Page>
  const refresh = () => { list.reload(); images.reload(); setVersion(v => v + 1) }
  const upload = async (files: File[]) => {
    if (!files.length || progress) return
    setProblem(''); setSkipped([])
    const bad: typeof skipped = []
    try {
      for (let i = 0; i < files.length;) {
        setProgress(`Importing… ${i} of ${files.length} done`)
        const form = new FormData()
        // Small photos travel together, because each request waits for the database. Large ones go in smaller groups.
        for (let n = 0, bytes = 0; i < files.length && n < 50 && (!n || bytes + files[i].size <= 40e6); i++, n++) {
          form.append('files', files[i]); bytes += files[i].size
        }
        form.append('source', source); form.append('licence', licence); form.append('lot', lot)
        bad.push(...(await api<{ skipped: typeof skipped }>(`/datasets/${id}/images`, 'POST', form)).skipped)
      }
    } catch (e) { setProblem(errorText(e)) }
    setSkipped(bad); setProgress(''); refresh()
  }
  const showImport = open || !images.data.length
  const waiting = images.data.filter(i => i.status === 'todo' && !i.regions && !i.texts).length
  const next = images.data.find(i => i.status === 'needs_fix') ?? images.data.find(i => i.status === 'todo')
  const reviews = images.data.filter(i => i.status === 'in_review').length
  const shown = images.data.filter(i => !filter || i.status === filter)
  return (
    <Page title={ds.name} back={<Back to="/datasets" label="Datasets" />} actions={<>{next && <LinkButton to={`/annotate/${next.id}`} variant="primary"><PenTool size={16} /> {next.status === 'needs_fix' ? 'Fix images' : 'Continue annotating'}</LinkButton>}
      {reviews > 0 && <LinkButton to={`/review?dataset=${ds.id}`} variant={next ? 'outline' : 'primary'}><ListChecks size={16} /> Review ({reviews})</LinkButton>}
      <Button aria-expanded={classesOpen} onClick={() => setClassesOpen(!classesOpen)}><Tags size={16} /> Seed classes</Button>
      {images.data.length > 0 && <a href={`/api/datasets/${ds.id}/download`} download title="Every photo, labelled copies with a colour key, and spreadsheets"
        className="inline-flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-3.5 py-2 justify-center font-semibold whitespace-nowrap text-gray-700 shadow-xs hover:bg-gray-50 pointer-coarse:min-h-11"><Download size={16} /> Download dataset</a>}
      {!showImport && <Button onClick={() => setOpen(true)}><Upload size={16} /> Import images</Button>}</>}>
      {problem && <Notice>{problem}</Notice>}
      {skipped.length > 0 && <div role="status" className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-amber-900"><b>{skipped.length} file(s) skipped</b>
        <ul className="mt-1 max-h-32 overflow-y-auto">{skipped.map((s, i) => <li key={i}>{s.filename}: {s.reason}</li>)}</ul></div>}
      {classesOpen && <Classes ds={ds} onSaved={() => { list.reload(); images.reload() }} />}
      {showImport && <section className="card mb-6 p-5">
        <p className="mb-4">Import one lot at a time. Photos of one lot are never divided between training and test data, so test results stay honest.</p>
        <div className="mb-4 grid gap-4 sm:grid-cols-3">
          <label className="grid gap-1.5 font-medium text-ink">Seed lot (recommended)<input className="field font-normal" maxLength={80} placeholder="LOT-2026-014" value={lot} onChange={e => setLot(e.target.value)} /></label>
          <label className="grid gap-1.5 font-medium text-ink">Source (optional)<input className="field font-normal" maxLength={300} placeholder="Where the images came from" value={source} onChange={e => setSource(e.target.value)} /></label>
          <label className="grid gap-1.5 font-medium text-ink">Licence (optional)<input className="field font-normal" maxLength={120} placeholder="CC BY 4.0" value={licence} onChange={e => setLicence(e.target.value)} /></label></div>
        <div onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); void upload([...e.dataTransfer.files]) }} className="grid justify-items-center gap-3 rounded-xl border-2 border-dashed border-gray-300 p-5 sm:p-8">
          <input ref={input} type="file" multiple hidden accept="image/jpeg,image/png,image/webp" onChange={e => { void upload([...e.target.files ?? []]); e.target.value = '' }} />
          <input ref={camera} type="file" hidden accept="image/jpeg" capture="environment" onChange={e => { void upload([...e.target.files ?? []]); e.target.value = '' }} />
          <div className="flex flex-wrap justify-center gap-2"><Button disabled={!!progress} onClick={() => input.current!.click()}><Upload size={16} /> Choose images</Button>
            <Button className="!hidden pointer-coarse:!inline-flex" disabled={!!progress} onClick={() => camera.current!.click()}><Camera size={16} /> Take photo</Button></div>
          <p role="status" className="text-center">{progress || 'or drop them here. JPEG, PNG or WebP, up to 40 MB each.'}</p></div></section>}
      <LotAdvice ds={ds} version={version} onChanged={refresh} />
      <BulkDetect ds={ds} waiting={waiting} onDone={refresh} />
      {images.data.length > 0 && <>
        {picked && <SelectionBar ds={ds} picked={picked} shown={shown} onPick={setPicked} onChanged={refresh} onClose={() => setPicked(undefined)} />}
        <div className="mb-4 flex flex-wrap items-center gap-2" role="group" aria-label="Filter by status">{(['', 'todo', 'needs_fix', 'in_review', 'gold'] as const).map(s =>
          <button key={s} type="button" aria-pressed={filter === s} onClick={() => setFilter(s)} className={'rounded-full border px-3 py-1 font-medium ' + (filter === s ? 'border-brand-600 bg-brand-50 text-brand-700' : 'border-gray-300 bg-white')}>
            {s ? STATUS[s].label : 'All'} {s ? ds.counts[s] ?? 0 : ds.total}</button>)}
          {!picked && <Button className="ml-auto" onClick={() => setPicked(new Set())}><CheckSquare size={16} /> Select images</Button>}</div>
        {shown.length ? <Grid key={filter} items={shown} picked={picked} onPick={setPicked} /> : <Empty title="No images with this status" />}</>}
      <DeleteDataset ds={ds} onDeleted={() => nav('/datasets')} />
    </Page>
  )
}
