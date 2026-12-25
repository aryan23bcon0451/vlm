import { Component, useSyncExternalStore, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { LucideIcon } from 'lucide-react'
import type { Check, Status } from './api'
import { ArrowLeft, CircleAlert, CircleCheck, TriangleAlert } from 'lucide-react'

export const STACK = 'not ((min-width: 64rem) or ((orientation: landscape) and (max-height: 600px) and (min-width: 35rem)))'
export function useMedia(query: string) {
  return useSyncExternalStore(f => { const m = matchMedia(query); m.addEventListener('change', f); return () => m.removeEventListener('change', f) }, () => matchMedia(query).matches)
}

const styles = {
  primary: 'bg-brand-600 text-white border-brand-600 hover:bg-brand-700',
  outline: 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50',
  danger: 'bg-white text-red-700 border-red-300 hover:bg-red-50',
}
const base = 'inline-flex items-center justify-center gap-2 rounded-lg border px-3.5 py-2 font-semibold shadow-xs transition-colors whitespace-nowrap pointer-coarse:min-h-11 disabled:opacity-50 disabled:cursor-not-allowed '
type Variant = keyof typeof styles

export function Button({ variant = 'outline', className = '', ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return <button type="button" {...p} className={base + styles[variant] + ' ' + className} />
}
export function LinkButton({ to, variant = 'outline', children }: { to: string; variant?: Variant; children: ReactNode }) {
  return <Link to={to} className={base + styles[variant]}>{children}</Link>
}

/** Goes to the page above this one, so it works the same however the page was opened. */
export function Back({ to = '/', label = 'Dashboard' }: { to?: string; label?: string }) {
  return <Link to={to} aria-label={`Back to ${label}`} className={base + styles.outline}><ArrowLeft size={16} /> {label}</Link>
}

export function Page({ title, actions, back = <Back />, children }: { title: ReactNode; actions?: ReactNode; back?: ReactNode; children: ReactNode }) {
  return (
    <div className="mx-auto max-w-6xl p-4 sm:p-5 lg:p-8">
      {back && <div className="mb-4">{back}</div>}
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <h1 className="min-w-0 text-2xl wrap-anywhere">{title}</h1>
        <div className="flex flex-wrap gap-2 max-sm:w-full max-sm:*:grow">{actions}</div>
      </div>
      {children}
    </div>
  )
}

export function Card({ title, more, children, className = '' }: { title: string; more?: string; children: ReactNode; className?: string }) {
  return (
    <section className={'card flex min-w-0 flex-col p-4 sm:p-5 ' + className}>
      <div className="mb-4 flex items-center justify-between border-b border-line pb-4">
        <h2 className="text-base">{title}</h2>
        {more && <Link to={more} className="text-xs font-semibold text-brand-700 hover:underline" aria-label={`See more: ${title}`}>See more</Link>}
      </div>
      {children}
    </section>
  )
}

export function IconDisc({ icon: Icon }: { icon: LucideIcon }) {
  return <span className="grid size-10 shrink-0 place-items-center rounded-full bg-brand-50 text-brand-600"><Icon size={19} /></span>
}

const tones = {
  gray: 'border-gray-200 bg-gray-50 text-gray-700', amber: 'border-amber-200 bg-amber-50 text-amber-800',
  red: 'border-red-200 bg-red-50 text-red-700', green: 'border-green-200 bg-green-50 text-green-700',
  purple: 'border-brand-100 bg-brand-50 text-brand-700',
}
export function Badge({ tone, children }: { tone: keyof typeof tones; children: ReactNode }) {
  return <span className={'rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap ' + tones[tone]}>{children}</span>
}
export const STATUS: Record<Status, { label: string; tone: keyof typeof tones }> = {
  todo: { label: 'To annotate', tone: 'gray' }, in_review: { label: 'In review', tone: 'purple' },
  needs_fix: { label: 'Needs fix', tone: 'red' }, gold: { label: 'Gold', tone: 'green' },
}
export function StatusBadge({ s }: { s: { status: Status; provisional: boolean } }) {
  const { label, tone } = STATUS[s.status]
  return <Badge tone={tone}>{label}{s.provisional && ' (provisional)'}</Badge>
}

export function Progress({ value, label }: { value: number; label: string }) {
  return (
    <div role="progressbar" aria-label={label} aria-valuenow={Math.round(value * 100)} aria-valuemin={0} aria-valuemax={100} className="h-2 overflow-hidden rounded-full bg-gray-200">
      <div className="h-full rounded-full bg-brand-600 transition-[width] duration-500" style={{ width: `${value * 100}%` }} />
    </div>
  )
}

export function Notice({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return <div role="alert" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-red-800">{children}{action}</div>
}
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="card grid justify-items-center gap-4 px-6 py-14 text-center"><h2 className="text-base">{title}</h2>{children}</div>
}
export function State({ error, reload }: { error?: string; reload: () => void }) {
  return error ? <Notice action={<Button onClick={reload}>Try again</Button>}>{error}</Notice> : <p className="p-6" role="status">Loading…</p>
}

/** Shows a message instead of a blank page if a screen breaks. */
export class Guard extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() {
    return this.state.failed ? <div className="p-8"><Empty title="This page stopped working"><p>Your saved work is safe.</p><Button variant="primary" onClick={() => location.reload()}>Reload page</Button></Empty></div> : this.props.children
  }
}

export function Checks({ checks, onPick }: { checks: Check[]; onPick?: (ref: string) => void }) {
  if (!checks.length) return <p className="flex items-center gap-2 text-green-700"><CircleCheck size={16} /> All checks pass</p>
  return (
    <ul className="grid gap-1.5">
      {checks.map((c, i) => {
        const Icon = c.severity === 'fail' ? CircleAlert : TriangleAlert
        const body = <><Icon size={16} className={'mt-0.5 shrink-0 ' + (c.severity === 'fail' ? 'text-red-600' : 'text-amber-600')} />
          <span><span className="sr-only">{c.severity === 'fail' ? 'Failed: ' : 'Warning: '}</span>{c.message}</span></>
        return <li key={i}>{c.ref && onPick
          ? <button type="button" className="flex gap-2 text-left hover:underline" onClick={() => onPick(c.ref!)}>{body}</button>
          : <span className="flex gap-2">{body}</span>}</li>
      })}
    </ul>
  )
}
