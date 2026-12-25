import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { LogOut, Trash2, UserPlus } from 'lucide-react'
import { api, errorText, isAdmin, session, setName, useApi, type User } from './api'
import { Button, Card, Notice, State } from './ui'

type Me = { login: boolean; setup: boolean; user: User | null }
const labelStyle = 'grid gap-1.5 font-medium text-ink'

function Mark() {
  return <svg viewBox="0 0 24 24" className="size-10" aria-hidden><circle cx="12" cy="12" r="11" fill="#e9d7fe" /><circle cx="12" cy="12" r="7.5" fill="#9e77ed" /><circle cx="12" cy="12" r="4" fill="#6941c6" /></svg>
}

function SignIn({ setup, again, onDone }: { setup: boolean; again: boolean; onDone: () => Promise<void> }) {
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState(false)
  const [sent, setSent] = useState(false)
  const creating = setup || asking
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
    if (creating && f.password !== f.repeat) return setProblem('The two passwords are different')
    setBusy(true); setProblem('')
    try { await api(setup ? '/auth/setup' : asking ? '/auth/request' : '/auth/login', 'POST', f); if (asking) { setSent(true); setAsking(false); setBusy(false) } else await onDone() } catch (e) { setProblem(errorText(e)); setBusy(false) }
  }
  if (sent) return <div className="grid min-h-dvh place-items-center p-4 sm:p-5"><div className="card grid w-full max-w-sm justify-items-center gap-4 p-7 text-center" role="status"><Mark /><h1 className="text-xl">Request sent</h1>
    <p>The administrator now decides. Once you are approved, sign in with the email and password you just entered.</p><Button variant="primary" onClick={() => setSent(false)}>Back to sign in</Button></div></div>
  return <div className="grid min-h-dvh place-items-center p-4 sm:p-5">
    <form onSubmit={submit} className="card grid w-full max-w-sm gap-4 p-5 sm:p-7">
      <div className="grid justify-items-center gap-3 text-center"><Mark /><h1 className="text-xl">{setup ? 'Create the administrator' : asking ? 'Request access' : again ? 'Sign in again' : 'Sign in to SeedGround'}</h1>
        <p>{setup ? 'This first account manages SeedGround and approves other people.' : asking ? 'The administrator must approve you before you can sign in.' : again ? 'Your session ended. Your page is still open, and unsaved work is kept.' : 'Only approved people can sign in.'}</p></div>
      {problem && <div className="-mb-4"><Notice>{problem}</Notice></div>}
      {creating && <label className={labelStyle}>Your name<input name="name" required maxLength={60} pattern=".*\S.*" autoComplete="name" className="field font-normal" /><span className="text-xs font-normal text-body">Shown on everything you annotate or review.</span></label>}
      <label className={labelStyle}>Email<input name="email" type="email" required autoFocus autoComplete="username" className="field font-normal" /></label>
      <label className={labelStyle}>Password<input name="password" type="password" required minLength={creating ? 8 : 1} maxLength={72} autoComplete={creating ? 'new-password' : 'current-password'} className="field font-normal" />
        {creating && <span className="text-xs font-normal text-body">At least 8 characters.</span>}</label>
      {creating && <label className={labelStyle}>Repeat password<input name="repeat" type="password" required autoComplete="new-password" className="field font-normal" /></label>}
      <Button type="submit" variant="primary" disabled={busy}>{busy ? 'One moment…' : setup ? 'Create account' : asking ? 'Send request' : 'Sign in'}</Button>
      {!setup && !again && <Button onClick={() => { setAsking(!asking); setProblem('') }}>{asking ? 'Back to sign in' : 'Request access'}</Button>}
      {!creating && <p className="text-center text-xs">Forgot your password? Ask your administrator to set a new one.</p>}
    </form>
  </div>
}

/** Shows the app only to signed-in people. If a session ends later, the form covers the page so open work is not lost. */
export function Gate({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me>()
  const [error, setError] = useState('')
  const [ended, setEnded] = useState(false)
  const load = useCallback(async () => {
    setError('')
    try {
      const m = await api<Me>('/auth/me')
      const other = session.user && m.user && session.user.user_id !== m.user.user_id
      session.login = m.login; session.user = m.user
      if (m.user) setName(m.user.name)
      if (other) return location.reload() // somebody else signed in: start with clean pages
      setMe(m); setEnded(false)
    } catch (e) { setError(errorText(e)) }
  }, [])
  useEffect(() => { void load() }, [load])
  useEffect(() => { const f = () => setEnded(true); addEventListener('signed-out', f); return () => removeEventListener('signed-out', f) }, [])
  if (!me) return <State error={error} reload={load} />
  if (me.login && !me.user) return <SignIn setup={me.setup} again={false} onDone={load} />
  return <><div inert={ended}>{children}</div>{ended && <div role="dialog" aria-modal="true" aria-label="Sign in again" className="fixed inset-0 z-50 overflow-y-auto bg-ink/50"><SignIn setup={false} again onDone={load} /></div>}</>
}

export async function signOut() {
  await api('/auth/logout', 'POST')
  location.href = '/'
}

export function Account() {
  const user = session.user!
  const [open, setOpen] = useState(false)
  const [note, setNote] = useState('')
  const [problem, setProblem] = useState('')
  return <Card title="Your account" className="mb-5">
    {problem && <Notice>{problem}</Notice>}
    <div className="flex flex-wrap items-center gap-3"><p className="min-w-48 flex-1"><b className="block text-ink">{user.name}</b>{user.email} · {user.role === 'admin' ? 'Administrator' : 'Member'}</p>
      {!open && <Button onClick={() => { setOpen(true); setNote('') }}>Change password</Button>}
      <Button onClick={() => signOut().catch(e => setProblem(errorText(e)))}><LogOut size={16} /> Sign out</Button></div>
    {open && <form className="mt-4 flex flex-wrap items-end gap-3" onSubmit={async e => {
      e.preventDefault(); setProblem('')
      const f = Object.fromEntries(new FormData(e.currentTarget))
      try { await api('/auth/password', 'POST', f); setOpen(false); setNote('Password changed. Other browsers were signed out.') } catch (e) { setProblem(errorText(e)) }
    }}>
      <input type="hidden" autoComplete="username" value={user.email} readOnly />
      <label className={labelStyle}>Current password<input name="current" type="password" required autoComplete="current-password" className="field font-normal" /></label>
      <label className={labelStyle}>New password (at least 8)<input name="new" type="password" required minLength={8} maxLength={72} autoComplete="new-password" className="field font-normal" /></label>
      <Button type="submit" variant="primary">Save password</Button><Button onClick={() => setOpen(false)}>Cancel</Button></form>}
    <p role="status" className="mt-2 text-green-700">{note}</p>
  </Card>
}

type Waiting = { user_id: string; email: string; name: string; created_at: number }
/** How many people wait for approval. Checked every minute and after each decision. */
export function useWaiting() {
  const [count, setCount] = useState(0)
  useEffect(() => {
    if (!session.login || !isAdmin()) return
    const check = () => { api<Waiting[]>('/auth/requests').then(r => setCount(r.length), () => {}) }
    check()
    const timer = setInterval(check, 60_000)
    addEventListener('requests', check)
    return () => { clearInterval(timer); removeEventListener('requests', check) }
  }, [])
  return count
}

function Requests({ onApproved }: { onApproved: () => void }) {
  const { data, error, reload } = useApi<Waiting[]>('/auth/requests')
  const count = useWaiting()
  const [roles, setRoles] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [problem, setProblem] = useState('')
  useEffect(reload, [count, reload]) // a new request appears without refreshing the page
  const decide = async (r: Waiting, what: 'approve' | 'decline') => {
    setBusy(true); setProblem(''); setNote('')
    try {
      await api(`/auth/requests/${r.user_id}/${what}`, 'POST', { role: roles[r.user_id] ?? 'member' })
      setNote(what === 'approve' ? `${r.name} can sign in now.` : `${r.name}’s request was declined.`); onApproved()
    } catch (e) { setProblem(errorText(e)) }
    setBusy(false); reload(); dispatchEvent(new Event('requests'))
  }
  return <Card title={data?.length ? `Access requests (${data.length})` : 'Access requests'} className="mb-5">
    {problem && <Notice>{problem}</Notice>}
    {!data ? <State error={error} reload={reload} /> : !data.length ? <p>Nobody is waiting. New people choose “Request access” on the sign-in page.</p> : <>
      <p className="mb-4">Approve only people you know. Emails are not checked, so ask the person if you are unsure.</p>
      <ul className="divide-y divide-line rounded-xl border border-line">{data.map(r => <li key={r.user_id} className="flex flex-wrap items-center gap-3 p-3">
        <span className="min-w-44 flex-1"><b className="text-ink">{r.name}</b><span className="block text-xs break-all">{r.email} · asked {new Date(r.created_at * 1000).toLocaleString()}</span></span>
        <select aria-label={`Role for ${r.name}`} className="field !w-40" value={roles[r.user_id] ?? 'member'} onChange={e => setRoles({ ...roles, [r.user_id]: e.target.value })}><option value="member">Member</option><option value="admin">Administrator</option></select>
        <Button variant="primary" disabled={busy} aria-label={`Approve ${r.name}`} onClick={() => decide(r, 'approve')}>Approve</Button>
        <Button variant="danger" disabled={busy} aria-label={`Decline ${r.name}`} onClick={() => decide(r, 'decline')}>Decline</Button></li>)}</ul></>}
    <p role="status" className="mt-3 text-green-700">{note}</p>
  </Card>
}

type Member = User & { you: boolean }
export function Members() {
  const { data, error, reload } = useApi<Member[]>('/auth/members')
  const [adding, setAdding] = useState(false)
  const [asking, setAsking] = useState<{ id: string; what: 'remove' | 'password' }>()
  const [note, setNote] = useState('')
  const [problem, setProblem] = useState('')
  const act = async (path: string, body: object, done: string) => {
    setProblem(''); setNote('')
    try { await api('/auth/members' + path, 'POST', body); setAsking(undefined); setNote(done); reload() } catch (e) { setProblem(errorText(e)) }
  }
  return <><Requests onApproved={reload} /><Card title="People" className="mb-5">
    <p className="mb-4">Members can upload, annotate, review and export. Administrators can also delete, change the quality checks and manage people. An image is only fully Gold when a different person approves it.</p>
    {problem && <Notice>{problem}</Notice>}
    {!data ? <State error={error} reload={reload} /> : <ul className="mb-4 divide-y divide-line rounded-xl border border-line">{data.map(m => <li key={m.user_id} className="p-3">
      <div className="flex flex-wrap items-center gap-3"><span className="min-w-44 flex-1"><b className="text-ink">{m.name}{m.you && ' (you)'}</b><span className="block text-xs">{m.email}</span></span>
        {m.you ? <span>Administrator</span> : <>
          <select aria-label={`Role of ${m.name}`} className="field !w-40" value={m.role} onChange={e => act(`/${m.user_id}/role`, { role: e.target.value }, `${m.name}’s role was changed.`)}><option value="member">Member</option><option value="admin">Administrator</option></select>
          <Button onClick={() => setAsking({ id: m.user_id, what: 'password' })}>Reset password</Button>
          <Button variant="danger" aria-label={`Remove ${m.name}`} onClick={() => setAsking({ id: m.user_id, what: 'remove' })}><Trash2 size={16} /></Button></>}</div>
      {asking?.id === m.user_id && (asking.what === 'remove'
        ? <div className="mt-3 flex flex-wrap items-center gap-2 text-red-700">Remove {m.name}? They are signed out at once. Their work stays.
          <Button variant="danger" onClick={() => act(`/${m.user_id}/remove`, {}, `${m.name} no longer has access.`)}>Remove</Button><Button onClick={() => setAsking(undefined)}>Cancel</Button></div>
        : <form className="mt-3 flex flex-wrap items-end gap-2" onSubmit={e => { e.preventDefault(); void act(`/${m.user_id}/password`, Object.fromEntries(new FormData(e.currentTarget)), `${m.name} has a new password.`) }}>
          <label className={labelStyle}>New password for {m.name}<input name="new" type="password" required minLength={8} maxLength={72} autoComplete="new-password" className="field font-normal" /></label>
          <Button type="submit" variant="primary">Set password</Button><Button onClick={() => setAsking(undefined)}>Cancel</Button></form>)}
    </li>)}</ul>}
    {adding ? <form className="grid items-end gap-3 sm:grid-cols-2" onSubmit={async e => {
      e.preventDefault(); setProblem(''); setNote('')
      const f = Object.fromEntries(new FormData(e.currentTarget))
      try {
        const r = await api<{ existing_account: boolean }>('/auth/members', 'POST', f)
        setAdding(false); reload()
        setNote(r.existing_account ? `${f.name} can sign in with the password they already have in this Supabase project. The one you typed was not used.` : `${f.name} can sign in now. Give them the password privately and ask them to change it.`)
      } catch (e) { setProblem(errorText(e)) }
    }}>
      <label className={labelStyle}>Name<input name="name" required maxLength={60} pattern=".*\S.*" autoComplete="off" className="field font-normal" /></label>
      <label className={labelStyle}>Email<input name="email" type="email" required autoComplete="off" className="field font-normal" /></label>
      <label className={labelStyle}>First password (at least 8)<input name="password" type="password" required minLength={8} maxLength={72} autoComplete="new-password" className="field font-normal" /></label>
      <label className={labelStyle}>Role<select name="role" className="field font-normal"><option value="member">Member</option><option value="admin">Administrator</option></select></label>
      <div className="flex gap-2"><Button type="submit" variant="primary">Add person</Button><Button onClick={() => setAdding(false)}>Cancel</Button></div></form>
      : <Button onClick={() => setAdding(true)}><UserPlus size={16} /> Add person</Button>}
    <p role="status" className="mt-3 text-green-700">{note}</p>
  </Card></>
}
