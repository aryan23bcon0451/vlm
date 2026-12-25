import { useEffect, useState } from 'react'
import { api, errorText, getName, isAdmin, session, setName, useApi } from './api'
import { Account, Members } from './Auth'
import { Button, Card, Notice, Page, State } from './ui'

type Health = { database: string; photo_copies: boolean; photos_waiting: number; last_backup: number | null; backups: boolean }
function Status() {
  const { data, error, reload } = useApi<Health>('/health')
  const row = (name: string, ok: boolean, text: string) => <li className="flex items-center gap-3 py-2.5"><span aria-hidden className={'size-2.5 shrink-0 rounded-full ' + (ok ? 'bg-green-600' : 'bg-amber-500')} /><span className="w-24 shrink-0 font-medium text-ink sm:w-32">{name}</span><span className="min-w-0 wrap-anywhere">{text}</span></li>
  return <Card title="System status" className="mb-5">{!data ? <State error={error} reload={reload} /> : <ul className="divide-y divide-line">
    {row('Database', true, `Connected (${data.database})`)}
    {row('Photo copies', data.photo_copies && !data.photos_waiting, !data.photo_copies ? 'Off. Photos are only on this computer.' : data.photos_waiting ? `${data.photos_waiting} still to copy to Supabase Storage` : 'Every photo is in Supabase Storage')}
    {row('Last backup', !!data.last_backup, !data.backups ? 'Not made on this server. Open SeedGround on your own computer once a week to save one.' : data.last_backup ? `${new Date(data.last_backup * 1000).toLocaleString()}, in data\\backups` : 'None yet')}</ul>}</Card>
}

const FIELDS: [string, string, string, number, number, number][] = [
  ['min_side', 'Shortest image side (px)', 'Smaller images get a warning.', 1, 10000, 1],
  ['min_blur', 'Minimum sharpness', 'Measured on the most detailed areas. Lower values accept blurrier images.', 0, 10000, 1],
  ['dup_distance', 'Near-duplicate sensitivity (0–20)', 'Higher values treat less similar images as duplicates.', 0, 20, 1],
  ['min_box_side', 'Smallest region side (px)', 'Smaller regions fail.', 1, 1000, 1],
  ['dup_region_iou', 'Duplicate region overlap (0.1–1)', 'Same-label regions overlapping more than this fail.', 0.1, 1, 0.01],
]

export default function Settings() {
  const { data, error, reload } = useApi<Record<string, number>>('/settings')
  const [form, setForm] = useState<Record<string, string>>()
  const [name, set] = useState(getName())
  const [problem, setProblem] = useState('')
  const [saved, setSaved] = useState('')
  useEffect(() => { if (data) setForm(Object.fromEntries(Object.entries(data).map(([k, v]) => [k, String(v)]))) }, [data])
  if (!form) return <State error={error} reload={reload} />
  return (
    <Page title="Settings">
      {problem && <Notice>{problem}</Notice>}
      <Status />
      {session.login ? <><Account />{isAdmin() && <Members />}</> :
      <Card title="Your name" className="mb-5"><form className="flex flex-wrap items-end gap-3" onSubmit={e => { e.preventDefault(); setName(name.trim()); setSaved('name') }}>
        <label className="grid flex-1 gap-1.5 font-medium text-ink">Recorded on everything you annotate or review<input required pattern=".*\S.*" maxLength={60} className="field font-normal" value={name} onChange={e => { set(e.target.value); setSaved('') }} /></label>
        <Button type="submit" variant="primary">Save name</Button><span role="status" className="text-green-700">{saved === 'name' && 'Saved'}</span></form></Card>}
      {isAdmin() && <Card title="Quality checks"><form onSubmit={async e => {
        e.preventDefault(); setProblem('')
        try { await api('/settings', 'PUT', Object.fromEntries(Object.entries(form).map(([k, v]) => [k, Number(v)]))); setSaved('checks') } catch (e) { setProblem(errorText(e)) }
      }}><div className="mb-5 grid gap-5 md:grid-cols-2">{FIELDS.map(([k, label, hint, min, max, step]) => <label key={k} className="grid gap-1.5 font-medium text-ink">{label}
        <input required type="number" min={min} max={max} step={step === 1 ? (k === 'min_blur' ? 'any' : 1) : 'any'} className="field font-normal" value={form[k]} onChange={e => { setForm({ ...form, [k]: e.target.value }); setSaved('') }} /><span className="text-xs font-normal text-body">{hint}</span></label>)}</div>
        <Button type="submit" variant="primary">Save checks</Button> <span role="status" className="ml-2 text-green-700">{saved === 'checks' && 'Saved'}</span></form></Card>}
    </Page>
  )
}
