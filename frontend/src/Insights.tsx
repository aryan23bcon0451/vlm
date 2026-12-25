import { useState } from 'react'
import { useApi, type Dataset } from './api'
import { Card, Empty, Page, State } from './ui'

type Data = { images: number; labels: [string, number][]; label_count: number; kinds: Record<string, number>; groups: Record<string, number>; sizes: number[]; heat: number[][]; issues: [string, number][] }
const ISSUES: Record<string, string> = {
  low_resolution: 'Low resolution', blurry: 'Blurry image', near_duplicate: 'Near-duplicate image', no_regions: 'No regions', no_label: 'Region without class', unknown_class: 'Class not in dataset list',
  out_of_bounds: 'Region outside image', tiny_region: 'Region too small', duplicate_region: 'Region drawn twice', no_text: 'No grounded text', empty_text: 'Empty text',
  broken_link: 'Broken phrase link', missing_region: 'Link to deleted region', not_grounded: 'Text not linked', no_answer: 'Question without answer',
  false_negative: 'Marked absent but present', incomplete: 'Class text misses seeds', wrong_class: 'Text links wrong class', count_mismatch: 'Count does not match', repeated_text: 'Repeated text', contradiction: 'Same text, different targets', unused_region: 'Region not mentioned',
}
const SIZES = ['Under 0.1%', '0.1–0.5%', '0.5–1%', '1–5%', 'Over 5%']

function Bars({ rows, empty }: { rows: [string, number][]; empty: string }) {
  const max = Math.max(1, ...rows.map(r => r[1]))
  if (!rows.some(r => r[1])) return <p>{empty}</p>
  return <ul className="grid gap-2.5">{rows.map(([name, n]) => <li key={name} title={`${name}: ${n}`} className="group grid grid-cols-[7rem_1fr] sm:grid-cols-[9.5rem_1fr] items-center gap-3">
    <span className="truncate text-ink">{name}</span><span className="flex items-center gap-2">
      {n > 0 && <span className="h-3.5 rounded-r bg-brand-600 group-hover:bg-brand-700" style={{ width: `${(n / max) * 85}%` }} />}<span className="text-xs tabular-nums">{n}</span></span></li>)}</ul>
}

export default function Insights() {
  const [ds, setDs] = useState('')
  const datasets = useApi<Dataset[]>('/datasets')
  const { data, error, reload } = useApi<Data>('/insights' + (ds ? `?dataset_id=${ds}` : ''))
  const peak = Math.max(1, ...(data?.heat.flat() ?? []))
  return (
    <Page title="Insights" actions={<select aria-label="Dataset" className="field" value={ds} onChange={e => setDs(e.target.value)}><option value="">All datasets</option>{datasets.data?.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}</select>}>
      {!data ? <State error={error} reload={reload} /> : !data.labels.length && !Object.keys(data.kinds).length ? <Empty title="Annotate some images to see insights" /> :
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <Card title={data.label_count > 12 ? `Regions per class (top 12 of ${data.label_count})` : 'Regions per class'}><Bars rows={data.labels} empty="No regions yet." /></Card>
          <Card title="Healthy, defect and foreign"><Bars empty="No regions yet." rows={[['Healthy seeds', data.groups.healthy ?? 0], ['Defects', data.groups.defect ?? 0], ['Foreign matter', data.groups.foreign ?? 0], ...(data.groups.unclassified ? [['No class', data.groups.unclassified] as [string, number]] : [])]} />
            <p className="mt-4 text-xs">Counts of annotated regions, not weight. Not an official purity result.</p></Card>
          <Card title="Texts per type"><Bars empty="No texts yet." rows={[['Referring', data.kinds.referring ?? 0], ['Caption', data.kinds.caption ?? 0], ['Q&A', data.kinds.qa ?? 0], ['Not present', data.kinds.negative ?? 0]]} /></Card>
          <Card title="Region size, as share of image"><Bars empty="No boxes or polygons yet." rows={data.sizes.map((n, i) => [SIZES[i], n])} /></Card>
          <Card title="Where region centres fall in the image">
            <div role="img" aria-label="Heatmap of region centres" className="grid aspect-[3/2] w-full grid-cols-12 gap-0.5">
              {data.heat.flatMap((row, y) => row.map((n, x) => <div key={`${x}-${y}`} title={`${n} region${n === 1 ? '' : 's'}`} className="rounded-sm hover:ring-2 hover:ring-ink"
                style={{ background: n ? `color-mix(in oklab, #53389e ${15 + (n / peak) * 85}%, #f4ebff)` : '#f2f4f7' }} />))}</div>
            <p className="mt-3 text-xs">Darker means more regions (highest: {peak}). A tight cluster can teach a model to guess position.</p></Card>
          <Card title="Images affected by each issue"><Bars empty="No issues found." rows={data.issues.map(([k, n]) => [ISSUES[k] ?? k, n])} /></Card>
        </div>}
    </Page>
  )
}
