import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ClipboardList, Image as ImageIcon, ListChecks, Medal, ScanSearch } from 'lucide-react'
import { imageUrl, useApi, type Dataset, type Sample } from './api'
import { SampleButton } from './Datasets'
import { Badge, Card, Empty, IconDisc, LinkButton, Notice, Page, Progress, State } from './ui'

function Stat({ icon, label, value, to }: { icon: typeof Medal; label: string; value: string | number; to: string }) {
  return <Link to={to} className="card flex gap-3 p-5 transition-shadow hover:shadow-md"><IconDisc icon={icon} />
    <span><span className="block font-semibold text-ink">{label}</span><span className="mt-1 block text-3xl font-semibold text-ink">{value}</span></span></Link>
}

function Ring({ value }: { value: number }) {
  const c = 2 * Math.PI * 50
  return <svg viewBox="0 0 120 120" className="w-40" role="img" aria-label={`${Math.round(value * 100)}% of images are Gold`}>
    <circle cx="60" cy="60" r="50" fill="none" stroke="#eaecf0" strokeWidth="11" />
    {value > 0 && <circle cx="60" cy="60" r="50" fill="none" stroke="#fdb913" strokeWidth="11" strokeLinecap="round" strokeDasharray={`${c * value} ${c}`} transform="rotate(-90 60 60)" />}
    <text x="60" y="67" textAnchor="middle" fontSize="20" fontWeight="600" fill="#101828">{Math.round(value * 100)}%</text></svg>
}

export default function Dashboard() {
  const images = useApi<Sample[]>('/images'), datasets = useApi<Dataset[]>('/datasets')
  const [problem, setProblem] = useState('')
  if (!images.data || !datasets.data) return <State error={images.error ?? datasets.error} reload={() => { images.reload(); datasets.reload() }} />
  const all = images.data
  if (!all.length) return <Page title="Dashboard" back={null}>{problem && <Notice>{problem}</Notice>}<Empty title="Start your first seed dataset">
    <p>Import images to annotate, or load nine drawn wheat samples to try the workflow.</p>
    <div className="flex gap-2"><LinkButton to="/datasets" variant="primary">Go to datasets</LinkButton><SampleButton onError={setProblem} /></div></Empty></Page>

  const by = (s: string) => all.filter(i => i.status === s)
  const gold = by('gold').length, review = by('in_review'), fix = by('needs_fix'), todo = by('todo')
  const next = fix[0] ?? todo[0]
  const ds = datasets.data.find(d => d.id === next?.dataset_id)
  const started = all.filter(i => i.score !== null)
  const avg = started.length ? Math.round(started.reduce((a, i) => a + i.score!, 0) / started.length) : null
  const recent = started.toSorted((a, b) => b.updated_at - a.updated_at).slice(0, 2)
  const queue = [...fix, ...review].slice(0, 3)
  return (
    <Page title="Dashboard" back={null}>
      <div className="grid gap-5 md:grid-cols-3">
        <Stat icon={ImageIcon} label="Images to annotate" value={todo.length} to="/annotate" />
        <Stat icon={Medal} label="Gold samples" value={`${gold}/${all.length}`} to="/datasets" />
        <Stat icon={ListChecks} label="Priority actions" value={fix.length + review.length} to={fix.length ? '/annotate' : '/review'} />
      </div>
      <div className="mt-5 grid grid-cols-1 gap-5 lg:grid-cols-2">
        <Card title="Next up" more="/datasets">
          {next && ds ? <div className="flex flex-1 flex-col">
            <div className="flex items-start justify-between gap-3"><span className="grid size-10 place-items-center rounded-lg border border-line text-ink"><ClipboardList size={18} /></span>
              <LinkButton to={`/annotate/${next.id}`}>{next.status === 'needs_fix' ? 'Fix sample' : 'Continue annotating'}</LinkButton></div>
            <p className="mt-3 text-xs">{ds.name}</p><p className="mt-1 text-base font-semibold text-ink wrap-anywhere">{next.filename}</p>
            <p className="mt-auto pt-8 pb-2 text-xs font-medium text-ink">{ds.counts.gold ?? 0}/{ds.total} Gold</p>
            <Progress label={`${ds.name}: gold`} value={(ds.counts.gold ?? 0) / ds.total} /></div> : <p>Every image is annotated.</p>}
        </Card>
        <Card title="Annotation quality" more="/insights">
          <div className="flex items-center gap-5 sm:gap-10"><dl><dt className="text-xs font-medium">Average score</dt><dd className="mt-1 mb-4 text-2xl font-semibold text-ink">{avg ?? '–'}</dd>
            <dt className="text-xs font-medium">Failed checks</dt><dd className="mt-1 text-2xl font-semibold text-ink">{started.reduce((a, i) => a + i.fails, 0)}</dd></dl>
            <figure className="mx-auto text-center"><Ring value={gold / all.length} /><figcaption className="mt-1 text-xs">Images that are Gold</figcaption></figure></div>
        </Card>
        <Card title="Recent samples" more="/datasets">
          {recent.length ? <ul className="grid gap-3">{recent.map(s => <li key={s.id}><Link to={s.status === 'in_review' ? `/review/${s.id}` : `/annotate/${s.id}`} className="group flex gap-4">
            <img src={imageUrl(s.id)} alt="" className="h-20 w-28 shrink-0 rounded-lg object-cover sm:w-32" />
            <span className="min-w-0"><span className="block text-base font-semibold text-ink wrap-anywhere group-hover:underline">{s.filename}</span><span className="mt-1 block">{s.regions} regions, {s.texts} texts</span></span></Link></li>)}</ul> : <p>Nothing annotated yet.</p>}
        </Card>
        <Card title="Review queue" more="/review">
          {queue.length ? <ul className="divide-y divide-line rounded-xl border border-line">{queue.map(s => <li key={s.id} className="flex flex-wrap items-center gap-3 p-3">
            <span className="grid size-9 shrink-0 place-items-center rounded-full bg-gray-100"><ScanSearch size={17} /></span>
            <span className="min-w-28 flex-1"><span className="block truncate font-medium text-ink">{s.filename}</span><span className="text-xs">by {s.annotated_by}</span></span>
            {s.status === 'needs_fix' ? <Badge tone="red">Needs fix</Badge> : s.warns ? <Badge tone="amber">{s.warns} warning{s.warns > 1 && 's'}</Badge> : <Badge tone="green">Checks pass</Badge>}
            <LinkButton to={s.status === 'needs_fix' ? `/annotate/${s.id}` : `/review/${s.id}`}>{s.status === 'needs_fix' ? 'Fix' : 'Review'}</LinkButton></li>)}</ul> : <p>Nothing is waiting.</p>}
        </Card>
      </div>
    </Page>
  )
}
