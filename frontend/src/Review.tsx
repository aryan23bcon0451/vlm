import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Check as Tick, Pencil, X } from 'lucide-react'
import { api, classColor, errorText, getName, imageUrl, useApi, type Detail, type Sample, type Text } from './api'
import Canvas from './Canvas'
import { Back, Button, Checks, Empty, LinkButton, Notice, State } from './ui'

const NAMES = { referring: 'Referring', caption: 'Caption', qa: 'Q&A', negative: 'Not present' }

export default function Review() {
  const { id } = useParams()
  const nav = useNavigate()
  // Without a dataset (from the Dashboard) the queue covers all of them.
  const ds = useSearchParams()[0].get('dataset'), scope = ds ? `?dataset=${ds}` : ''
  const queue = useApi<Sample[]>('/images?status=in_review' + (ds ? `&dataset_id=${ds}` : ''))
  const back = ds ? <Back to={`/datasets/${ds}`} label="Dataset" /> : <Back />
  const wanted = Number(id)
  const current = queue.data?.find(i => i.id === wanted) ?? queue.data?.[0]
  if (!queue.data) return <State error={queue.error} reload={queue.reload} />
  if (!current) return <div className="grid justify-items-start gap-4 p-5 *:last:w-full lg:p-8">{back}<Empty title="Nothing to review">{ds ? <LinkButton to={`/datasets/${ds}`} variant="primary">Go to the dataset</LinkButton> : <LinkButton to="/annotate" variant="primary">Annotate images</LinkButton>}</Empty></div>
  return (
    <div className="safe-bottom flex h-dvh flex-col px-2 pt-2 sm:px-4 sm:pt-4 lg:p-5">
      <div className="mb-2 flex items-center gap-3 lg:mb-4">{back}<h1 className="text-lg">Review <span className="font-normal text-body">({queue.data.length} waiting)</span></h1></div>
      <div className="mb-2 flex shrink-0 gap-2 overflow-x-auto p-0.5 lg:mb-4 short:hidden">
        {queue.data.map(s => <Link key={s.id} to={`/review/${s.id}${scope}`} aria-current={s.id === current.id} title={s.filename}
          className={'shrink-0 rounded-lg border-2 ' + (s.id === current.id ? 'border-brand-600' : 'border-transparent')}><img src={imageUrl(s.id)} alt={s.filename} className="h-11 w-16 rounded-md object-cover lg:h-14 lg:w-20" /></Link>)}
      </div>
      <Item key={current.id} id={current.id} done={() => {
        const i = queue.data!.findIndex(s => s.id === current.id), next = queue.data![i + 1] ?? queue.data![i - 1]
        nav((next ? `/review/${next.id}` : '/review') + scope, { replace: true }); queue.reload()
      }} />
    </div>
  )
}

function Item({ id, done }: { id: number; done: () => void }) {
  const { data, error, reload } = useApi<Detail>(`/images/${id}`)
  const nav = useNavigate()
  const [selected, setSelected] = useState<string[]>([])
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState('')
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  const act = async (action: 'approve' | 'reject' | 'reopen') => {
    if (busy || !data) return
    setBusy(true); setProblem('')
    try {
      await api(`/images/${id}/action`, 'POST', { action, revision: data.revision, reason })
      if (action === 'reopen') nav(`/annotate/${id}`); else done()
    } catch (e) { setProblem(errorText(e)); setBusy(false) }
  }
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || e.repeat || (e.target as HTMLElement).closest?.('input,textarea,select')) return
      if (e.key === 'a') void act('approve')
      if (e.key === 'r') { e.preventDefault(); setRejecting(true) }
      if (e.key === 'e') void act('reopen')
    }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  })
  if (!data) return <State error={error} reload={reload} />
  const { regions, texts } = data.annotation
  const ids = (t: Text) => (t.kind === 'caption' ? t.links.flatMap(l => l.region_ids) : t.region_ids)
  return (
    <div className="flex min-h-0 flex-1 gap-2 stack:flex-col lg:gap-4">
      <div className="min-h-0 min-w-0 flex-1"><Canvas url={imageUrl(id)} width={data.width} height={data.height} regions={regions} selected={selected} readOnly colorOf={l => classColor(data.classes, l)} onSelect={setSelected} /></div>
      <aside className="card flex min-h-0 flex-col side:w-72 side:shrink-0 lg:!w-[340px] stack:h-[46%]">
        <div className="relative min-h-0 flex-1 divide-y divide-line overflow-y-auto">
          <section className="p-4"><h2>{data.filename}</h2><p className="mt-1 text-xs">Annotated by {data.annotated_by} · annotation score {data.score}{data.lot && ` · lot ${data.lot}`}</p></section>
          <section className="p-4"><h2 className="mb-1">Is every seed outlined?</h2><p className="text-xs">{regions.length} regions drawn. Counts are wrong if any seed was missed, and no automatic check can tell.</p></section>
          <section className="p-4">
            <h2 className="mb-1">Does each text match its region?</h2><p className="mb-3 text-xs">Choose a text to highlight what it points to.</p>
            <div className="grid gap-2">{texts.map(t => <div key={t.id} className="rounded-lg border border-line p-3 hover:border-brand-500">
              <button type="button" className="w-full text-left" onClick={() => setSelected(ids(t))}>
                <span className="text-xs font-semibold text-brand-700">{NAMES[t.kind]}</span><span className="block text-ink">{t.text}</span>
                {t.kind === 'qa' && <span className="block">Answer: {t.answer}</span>}</button>
              {t.kind === 'caption' && <div className="mt-2 flex flex-wrap gap-1.5">{t.links.map((l, i) =>
                <button key={i} type="button" className="rounded-full border border-gray-300 px-2 py-0.5 text-xs hover:bg-gray-50" onClick={() => setSelected(l.region_ids)}>{t.text.slice(l.start, l.end)}</button>)}</div>}
            </div>)}</div>
          </section>
          <section className="p-4"><h2 className="mb-3">Checks</h2><Checks checks={data.checks} onPick={r => setSelected([r])} /></section>
        </div>
        <div className="border-t border-line p-3 lg:p-4">
          {problem && <Notice>{problem}</Notice>}
          {rejecting ? <form className="grid gap-2" onSubmit={e => { e.preventDefault(); void act('reject') }}>
            <label htmlFor="reason" className="font-medium text-ink">What needs fixing?</label>
            <textarea id="reason" autoFocus rows={2} maxLength={500} className="field" value={reason} onChange={e => setReason(e.target.value)} />
            <div className="flex gap-2"><Button type="submit" variant="danger" disabled={busy || !reason.trim()}>Send back</Button><Button onClick={() => setRejecting(false)}>Cancel</Button></div>
          </form> : <>
            {data.annotated_by === getName() && <p className="mb-3 text-xs">You annotated this one, so approving it marks it as provisional Gold.</p>}
            <div className="flex gap-2">
              <Button variant="primary" className="flex-1" title="Approve (A)" disabled={busy} onClick={() => act('approve')}><Tick size={16} /> Approve</Button>
              <Button variant="danger" title="Reject (R)" disabled={busy} onClick={() => setRejecting(true)}><X size={16} /> Reject</Button>
              <Button title="Edit (E)" aria-label="Edit" disabled={busy} onClick={() => act('reopen')}><Pencil size={16} /></Button>
            </div></>}
        </div>
      </aside>
    </div>
  )
}
