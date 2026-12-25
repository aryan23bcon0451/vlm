import { useCallback, useEffect, useState } from 'react'

export type Status = 'todo' | 'in_review' | 'needs_fix' | 'gold'
export type Kind = 'caption' | 'referring' | 'qa' | 'negative'
export type Region = { id: string; type: 'box' | 'polygon' | 'point'; label: string; coords: number[] }
export type SeedClass = { name: string; group: 'healthy' | 'defect' | 'foreign' }
/** Colours for the three groups; names always appear beside them. */
export const GROUPS = {
  healthy: { name: 'Healthy', color: '#067647' }, defect: { name: 'Defect', color: '#d92d20' }, foreign: { name: 'Foreign', color: '#175cd3' },
}
export const classColor = (classes: SeedClass[], label: string) => {
  const c = classes.find(c => c.name === label)
  return c ? GROUPS[c.group].color : '#7f56d9'
}
export type Link = { start: number; end: number; region_ids: string[] }
export type Text = { id: string; kind: Kind; text: string; answer: string; region_ids: string[]; links: Link[] }
export type Annotation = { regions: Region[]; texts: Text[] }
export type Check = { layer: string; severity: 'fail' | 'warn'; code: string; message: string; ref: string | null }
export type Sample = {
  id: number; dataset_id: number; filename: string; width: number; height: number; status: Status
  reject_reason: string; revision: number; annotated_by: string; reviewed_by: string; updated_at: number
  source: string; licence: string; lot: string; regions: number; texts: number; fails: number; warns: number
  score: number | null; provisional: boolean
}
export type Detail = Omit<Sample, 'regions' | 'texts'> & {
  position: number; total: number; previous: number | null; next: number | null // within the dataset
  next_open: number | null // the next one still to annotate or fix
  classes: SeedClass[]
  annotation: Annotation; checks: Check[]; events: { actor: string; action: string; detail: string; at: number }[]
}
export type Dataset = { id: number; name: string; crop: string; classes: SeedClass[]; counts: Partial<Record<Status, number>>; total: number; cover: number | null }
export type Splits = { train: number; val: number; test: number; images: number; lots: number; name_lots: number }
export type Release = {
  id: number; dataset: string; version: number; coords: string; created_at: number
  counts: { images: number; records: number; provisional: number; splits: Record<string, { images: number; records: number }> }
}

export type User = { user_id: string; email: string; name: string; role: 'admin' | 'member' }
/** Filled in by Gate before any page is shown. */
export const session: { login: boolean; user: User | null } = { login: false, user: null }
export const isAdmin = () => !session.login || session.user?.role === 'admin'

export const getName = () => localStorage.getItem('seedground.name') || 'You'
export const setName = (n: string) => { localStorage.setItem('seedground.name', n); dispatchEvent(new Event('name')) }

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message) }
}

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const headers: Record<string, string> = { 'X-Actor': encodeURIComponent(getName()) }
  const form = body instanceof FormData
  if (body && !form) headers['Content-Type'] = 'application/json'
  let res: Response
  for (let tries = 0; ; tries++) {
    try {
      res = await fetch('/api' + path, { method, headers, body: form ? body : body ? JSON.stringify(body) : undefined })
    } catch {
      throw new ApiError('Cannot reach the SeedGround server. Is it still running?', 0)
    }
    // A free server that was asleep answers with a waiting page instead of data for about a minute.
    if (res.headers.get('content-type')?.includes('json')) break
    if (method !== 'GET' || tries >= 20) throw new ApiError('The server is starting. Try again in a minute.', 503)
    await new Promise(r => setTimeout(r, 5000))
  }
  if (!res.ok) {
    if (res.status === 401) dispatchEvent(new Event('signed-out'))
    const detail = await res.json().then(j => j.detail, () => null)
    const text = typeof detail === 'string' ? detail : Array.isArray(detail) ? detail.map(d => d.msg).join('; ') : `Request failed (${res.status})`
    throw new ApiError(text, res.status)
  }
  return res.json()
}

export const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e))
export const imageUrl = (id: number) => `/api/images/${id}/file`

/** Loads JSON and ignores responses that arrive after the path has changed. */
export function useApi<T>(path: string | null) {
  const [state, set] = useState<{ path: string | null; data?: T; error?: string }>({ path })
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (!path) return
    let live = true
    api<T>(path).then(data => live && set({ path, data }), e => live && set({ path, error: errorText(e) }))
    return () => { live = false }
  }, [path, tick])
  const reload = useCallback(() => setTick(t => t + 1), [])
  return state.path === path ? { data: state.data, error: state.error, reload } : { data: undefined, error: undefined, reload }
}
