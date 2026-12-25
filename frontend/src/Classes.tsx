import { useState } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { api, errorText, GROUPS, type Dataset, type SeedClass } from './api'
import { Button, Card, Notice } from './ui'

export function Classes({ ds, onSaved }: { ds: Dataset; onSaved: () => void }) {
  const [rows, setRows] = useState<SeedClass[]>(ds.classes)
  const [problem, setProblem] = useState('')
  const [saved, setSaved] = useState(false)
  const change = (next: SeedClass[]) => { setRows(next); setSaved(false) }
  const set = (i: number, patch: Partial<SeedClass>) => change(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  return (
    <Card title="Seed classes" className="mb-6">
      {problem && <Notice>{problem}</Notice>}
      <form onSubmit={async e => {
        e.preventDefault(); setProblem('')
        try {
          await api(`/datasets/${ds.id}/classes`, 'PUT', { classes: rows.map(r => ({ ...r, name: r.name.trim() })) })
          setSaved(true); onSaved()
        } catch (e) { setProblem(errorText(e)) }
      }}>
        <p className="mb-4">Annotators choose from this list. The first ten get number keys, in this order.</p>
        <ul className="mb-4 grid gap-2 md:grid-cols-2">{rows.map((r, i) => <li key={i} className="flex gap-2">
          <input required pattern=".*\S.*" maxLength={60} aria-label={`Class ${i + 1} name`} className="field min-w-0" value={r.name} onChange={e => set(i, { name: e.target.value })} />
          <select aria-label={`Class ${i + 1} group`} className="field !w-28 shrink-0 sm:!w-32" value={r.group} onChange={e => set(i, { group: e.target.value as SeedClass['group'] })}>
            {Object.entries(GROUPS).map(([k, g]) => <option key={k} value={k}>{g.name}</option>)}</select>
          <button type="button" aria-label={`Remove ${r.name || 'class'}`} className="p-2 hover:text-red-600" onClick={() => change(rows.filter((_, j) => j !== i))}><Trash2 size={16} /></button></li>)}</ul>
        <div className="flex flex-wrap items-center gap-2"><Button onClick={() => change([...rows, { name: '', group: 'defect' }])}><Plus size={16} /> Add class</Button>
          <Button type="submit" variant="primary" disabled={!rows.length}>Save classes</Button><span role="status" className="text-green-700">{saved && 'Saved'}</span></div>
      </form>
    </Card>
  )
}
