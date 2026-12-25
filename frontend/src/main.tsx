import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, NavLink, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { ChartNoAxesColumn, Folder, LayoutGrid, LogOut, Package, Search, Settings as Gear } from 'lucide-react'
import './index.css'
import { errorText, getName, session } from './api'
import { Gate, signOut, useWaiting } from './Auth'
import { AnnotateNext, AnnotatePage } from './Annotate'
import Dashboard from './Dashboard'
import { DatasetPage, Datasets } from './Datasets'
import Export from './Export'
import Insights from './Insights'
import Review from './Review'
import Settings from './Settings'
import { Guard, Page } from './ui'

const NAV: [string, string, typeof Gear][] = [['/', 'Dashboard', LayoutGrid], ['/datasets', 'Datasets', Folder], ['/insights', 'Insights', ChartNoAxesColumn], ['/export', 'Export', Package]]

function Item({ to, label, icon: Icon, count = 0 }: { to: string; label: string; icon: typeof Gear; count?: number }) {
  // Annotating and reviewing happen inside a dataset.
  const inside = /^\/(annotate|review)/.test(useLocation().pathname) && to === '/datasets'
  return <NavLink to={to} end={to === '/'} title={label} className={({ isActive }) => 'relative flex items-center gap-3 rounded-md px-3 py-2 font-semibold text-gray-700 transition-colors max-lg:justify-center ' + (isActive || inside ? 'bg-brand-50 text-brand-700' : 'hover:bg-gray-50')}>
    <Icon size={19} className="shrink-0" /><span className="max-lg:sr-only">{label}</span>
    {count > 0 && <span title={`${count} waiting for access`} className="ml-auto rounded-full bg-brand-600 px-2 text-xs leading-5 text-white max-lg:absolute max-lg:top-0 max-lg:right-0">{count}<span className="sr-only"> waiting for access</span></span>}</NavLink>
}

function Logo() {
  return <svg viewBox="0 0 24 24" className="size-7 shrink-0" aria-hidden><circle cx="12" cy="12" r="11" fill="#e9d7fe" /><circle cx="12" cy="12" r="7.5" fill="#9e77ed" /><circle cx="12" cy="12" r="4" fill="#6941c6" /></svg>
}

function SearchBox({ className }: { className: string }) {
  const nav = useNavigate()
  return <form role="search" className={'relative ' + className} onSubmit={e => { e.preventDefault(); const q = String(new FormData(e.currentTarget).get('q')).trim(); nav(q ? `/datasets?q=${encodeURIComponent(q)}` : '/datasets') }}>
    <Search size={17} className="absolute top-1/2 left-3 -translate-y-1/2" /><input name="q" type="search" aria-label="Search files, lots, classes and text" placeholder="Search" className="field pl-9" /></form>
}

/** Bottom menu on phones, within reach of the thumb. */
function Tab({ to, label, icon: Icon, count = 0 }: { to: string; label: string; icon: typeof Gear; count?: number }) {
  return <NavLink to={to} end={to === '/'} className={({ isActive }) => 'relative grid min-w-0 flex-1 justify-items-center gap-0.5 rounded-lg py-1.5 text-[11px] font-medium ' + (isActive ? 'text-brand-700' : 'text-gray-600')}>
    {({ isActive }) => <><span className={'relative rounded-full px-4 py-1 ' + (isActive ? 'bg-brand-50' : '')}><Icon size={21} />
      {count > 0 && <span className="absolute -top-1 right-1 rounded-full bg-brand-600 px-1.5 text-[11px] leading-4 text-white">{count}<span className="sr-only"> waiting for access</span></span>}</span>{label}</>}</NavLink>
}

function Shell() {
  const { pathname } = useLocation()
  // Drawing needs the whole screen, and those pages have their own back button.
  const working = /^\/(annotate|review)/.test(pathname)
  const [name, setName] = useState(getName())
  const waiting = useWaiting()
  // A free server sleeps after 15 minutes without requests, which would interrupt somebody who is annotating.
  useEffect(() => { const t = setInterval(() => { if (!document.hidden) fetch('/healthz').catch(() => {}) }, 600_000); return () => clearInterval(t) }, [])
  useEffect(() => { const f = () => setName(getName()); addEventListener('name', f); return () => removeEventListener('name', f) }, [])
  return (
    <div className="safe-x flex min-h-dvh">
      <nav aria-label="Main" className="sticky top-0 flex h-dvh w-16 shrink-0 flex-col gap-1 overflow-y-auto max-md:hidden short:hidden border-r border-line bg-white p-2.5 lg:w-60 lg:p-4">
        <div className="mb-4 flex items-center gap-2.5 px-1 pt-1 text-base font-semibold text-ink max-lg:justify-center">
          <Logo /><span className="max-lg:hidden">SeedGround</span></div>
        <SearchBox className="mb-4 max-lg:hidden" />
        {NAV.map(([to, label, icon]) => <Item key={to} to={to} label={label} icon={icon} />)}
        <div className="mt-auto"><Item to="/settings" label="Settings" icon={Gear} count={waiting} /></div>
        <div className="mt-3 flex items-center gap-3 border-t border-line pt-4 max-lg:justify-center"><span className="grid size-9 shrink-0 place-items-center rounded-full bg-brand-100 font-semibold text-brand-700">{[...name][0].toUpperCase()}</span>
          <span className="min-w-0 max-lg:hidden"><span className="block truncate font-semibold text-ink">{name}</span><span className="text-xs">{!session.login ? 'On this computer' : session.user?.role === 'admin' ? 'Administrator' : 'Member'}</span></span>
          {session.login && <button type="button" aria-label="Sign out" title="Sign out" className="ml-auto rounded-md p-1.5 hover:bg-gray-100 max-lg:hidden" onClick={() => signOut().catch(e => alert(errorText(e)))}><LogOut size={17} /></button>}</div>
      </nav>
      <div className="flex min-w-0 flex-1 flex-col">
        {!working && <header className="flex items-center gap-3 border-b border-line bg-white px-4 py-2 lg:hidden">
          <span className="flex items-center gap-2 font-semibold text-ink md:hidden"><Logo /><span className="max-[22rem]:hidden">SeedGround</span></span><SearchBox className="ml-auto w-full max-w-md" /></header>}
        <main className={'min-w-0 flex-1 ' + (working ? '' : 'max-md:pb-24 short:pb-24')}><Guard key={pathname.split('/')[1]}><Outlet /></Guard></main>
      </div>
      {!working && <nav aria-label="Main, small screens" className="safe-bottom fixed inset-x-0 bottom-0 z-20 hidden gap-1 border-t border-line bg-white px-2 pt-1 max-md:flex short:flex">
        {NAV.map(([to, label, icon]) => <Tab key={to} to={to} label={label} icon={icon} />)}<Tab to="/settings" label="Settings" icon={Gear} count={waiting} /></nav>}
    </div>
  )
}

// Canvas labels are measured once, so the font must be ready before the first draw.
await document.fonts.load('600 12px "Inter Variable"').catch(() => {})
createRoot(document.getElementById('root')!).render(<StrictMode><Gate><BrowserRouter><Routes><Route element={<Shell />}>
  <Route index element={<Dashboard />} /><Route path="datasets" element={<Datasets />} /><Route path="datasets/:id" element={<DatasetPage />} />
  <Route path="annotate" element={<AnnotateNext />} /><Route path="annotate/:id" element={<AnnotatePage />} />
  <Route path="review" element={<Review />} /><Route path="review/:id" element={<Review />} />
  <Route path="insights" element={<Insights />} /><Route path="export" element={<Export />} /><Route path="settings" element={<Settings />} />
  <Route path="*" element={<Page title="Page not found">{null}</Page>} />
</Route></Routes></BrowserRouter></Gate></StrictMode>)
