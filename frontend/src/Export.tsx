import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Download, PackageCheck } from 'lucide-react'
import { api, errorText, useApi, type Dataset, type Release, type Splits } from './api'
import { Badge, Button, Card, IconDisc, Notice, Page, State } from './ui'

export default function Export() {
  const datasets = useApi<Dataset[]>('/datasets'), releases = useApi<Release[]>('/releases')
  const [ds, setDs] = useState('')
  const [coords, setCoords] = useState('absolute')
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  const target = (datasets.data ?? []).filter(d => d.counts.gold), pick = target.find(d => String(d.id) === ds) ?? target[0]
  const splits = useApi<Splits>(pick ? `/datasets/${pick.id}/splits?gold=true` : null)
  if (!datasets.data || !releases.data) return <State error={datasets.error ?? releases.error} reload={() => { datasets.reload(); releases.reload() }} />
  const ready = target, chosen = pick
  const create = async () => {
    setBusy(true); setProblem('')
    try { await api('/releases', 'POST', { dataset_id: chosen.id, coords }); releases.reload() } catch (e) { setProblem(errorText(e)) }
    setBusy(false)
  }
  return (
    <Page title="Export">
      {problem && <Notice>{problem}</Notice>}
      <Card title="New release" className="mb-5">
        {chosen ? <div className="grid items-end gap-4 md:grid-cols-[1fr_1fr_auto]">
          <label className="grid gap-1.5 font-medium text-ink">Dataset<select className="field font-normal" value={chosen.id} onChange={e => setDs(e.target.value)}>{ready.map(d => <option key={d.id} value={d.id}>{d.name} ({d.counts.gold} Gold)</option>)}</select></label>
          <label className="grid gap-1.5 font-medium text-ink">Coordinates in the training file<select className="field font-normal" value={coords} onChange={e => setCoords(e.target.value)}>
            <option value="absolute">Image pixels</option><option value="norm1000">0–1000, relative to image size</option></select></label>
          <Button variant="primary" disabled={busy} onClick={create}>{busy ? 'Building…' : 'Create release'}</Button>
          <p className="md:col-span-3">Use the coordinate format your target model expects. Only Gold samples are included, split about 80/10/10 into train, val and test with each seed lot kept in one split. Use at least three lots to fill all three.</p>
          {splits.data && <p role="status" className={'rounded-lg border px-4 py-3 md:col-span-3 ' + (splits.data.val && splits.data.test ? 'border-line bg-gray-50' : 'border-amber-200 bg-amber-50 text-amber-900')}>
            This release would have <b>{splits.data.train} training, {splits.data.val} validation and {splits.data.test} test</b> images.
            {!(splits.data.val && splits.data.test) && <> A model cannot be tested fairly without test images. Approve images from more lots, or correct the lots on the <Link className="font-semibold underline" to={`/datasets/${chosen.id}`}>dataset page</Link>.</>}</p>}</div>
          : <p>Approve at least one sample as Gold to create a release.</p>}
      </Card>
      <Card title="Releases">
        {releases.data.length ? <ul className="divide-y divide-line rounded-xl border border-line">{releases.data.map(r => <li key={r.id} className="flex flex-wrap items-center gap-3 p-4">
          <IconDisc icon={PackageCheck} /><span className="min-w-48 flex-1"><span className="block font-medium text-ink">{r.dataset} v{r.version}</span>
            <span className="text-xs">{r.counts.images} images, {r.counts.records} records ({Object.entries(r.counts.splits).map(([k, v]) => `${k} ${v.images}`).join(', ')}) · {r.coords === 'absolute' ? 'pixels' : '0–1000'} · {new Date(r.created_at * 1000).toLocaleDateString()}</span></span>
          {r.counts.provisional > 0 && <Badge tone="amber">{r.counts.provisional} provisional</Badge>}
          <a href={`/api/releases/${r.id}/download`} className="inline-flex items-center gap-2 rounded-lg pointer-coarse:min-h-11 border border-gray-300 px-3.5 py-2 font-semibold text-gray-700 shadow-xs hover:bg-gray-50"><Download size={16} /> Download</a></li>)}</ul> : <p>No releases yet.</p>}
      </Card>
    </Page>
  )
}
