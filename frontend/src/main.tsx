import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, NavLink, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { ChartNoAxesColumn, Folder, LayoutGrid, Package, Search, Settings as Gear } from 'lucide-react'
import './index.css'
import { getName } from './api'
import { AnnotateNext, AnnotatePage } from './Annotate'
import Dashboard from './Dashboard'
import { DatasetPage, Datasets } from './Datasets'
import Export from './Export'
import Insights from './Insights'
import Review from './Review'
import Settings from './Settings'
import { Guard, Page } from './ui'

const NAV: [string, string, typeof Gear][] = [['/', 'Dashboard', LayoutGrid], ['/datasets', 'Datasets', Folder], ['/insights', 'Insights', ChartNoAxesColumn], ['/export', 'Export', Package]]

function Item({ to, label, icon: Icon }: { to: string; label: string; icon: typeof Gear }) {
  // Annotating and reviewing happen inside a dataset.
  const inside = /^\/(annotate|review)/.test(useLocation().pathname) && to === '/datasets'
  return <NavLink to={to} end={to === '/'} title={label} className={({ isActive }) => 'flex items-center gap-3 rounded-md px-3 py-2 font-semibold text-gray-700 transition-colors max-lg:justify-center ' + (isActive || inside ? 'bg-brand-50 text-brand-700' : 'hover:bg-gray-50')}>
    <Icon size={19} className="shrink-0" /><span className="max-lg:sr-only">{label}</span></NavLink>
}

function Shell() {
  const nav = useNavigate(), { pathname } = useLocation()
  const [name, setName] = useState(getName())
  useEffect(() => { const f = () => setName(getName()); addEventListener('name', f); return () => removeEventListener('name', f) }, [])
  return (
    <div className="flex min-h-screen">
      <nav aria-label="Main" className="sticky top-0 flex h-screen w-16 shrink-0 flex-col gap-1 border-r border-line bg-white p-2.5 lg:w-60 lg:p-4">
        <div className="mb-4 flex items-center gap-2.5 px-1 pt-1 text-base font-semibold text-ink max-lg:justify-center">
          <svg viewBox="0 0 24 24" className="size-7" aria-hidden><circle cx="12" cy="12" r="11" fill="#e9d7fe" /><circle cx="12" cy="12" r="7.5" fill="#9e77ed" /><circle cx="12" cy="12" r="4" fill="#6941c6" /></svg><span className="max-lg:hidden">SeedGround</span></div>
        <form role="search" className="relative mb-4 max-lg:hidden" onSubmit={e => { e.preventDefault(); const q = String(new FormData(e.currentTarget).get('q')).trim(); nav(q ? `/datasets?q=${encodeURIComponent(q)}` : '/datasets') }}>
          <Search size={17} className="absolute top-2.5 left-3" /><input name="q" type="search" aria-label="Search files, lots, classes and text" placeholder="Search" className="field pl-9" /></form>
        {NAV.map(([to, label, icon]) => <Item key={to} to={to} label={label} icon={icon} />)}
        <div className="mt-auto"><Item to="/settings" label="Settings" icon={Gear} /></div>
        <div className="mt-3 flex items-center gap-3 border-t border-line pt-4 max-lg:justify-center"><span className="grid size-9 shrink-0 place-items-center rounded-full bg-brand-100 font-semibold text-brand-700">{[...name][0].toUpperCase()}</span>
          <span className="min-w-0 max-lg:hidden"><span className="block truncate font-semibold text-ink">{name}</span><span className="text-xs">On this computer</span></span></div>
      </nav>
      <main className="min-w-0 flex-1"><Guard key={pathname.split('/')[1]}><Outlet /></Guard></main>
    </div>
  )
}

// Canvas labels are measured once, so the font must be ready before the first draw.
await document.fonts.load('600 12px "Inter Variable"').catch(() => {})
createRoot(document.getElementById('root')!).render(<StrictMode><BrowserRouter><Routes><Route element={<Shell />}>
  <Route index element={<Dashboard />} /><Route path="datasets" element={<Datasets />} /><Route path="datasets/:id" element={<DatasetPage />} />
  <Route path="annotate" element={<AnnotateNext />} /><Route path="annotate/:id" element={<AnnotatePage />} />
  <Route path="review" element={<Review />} /><Route path="review/:id" element={<Review />} />
  <Route path="insights" element={<Insights />} /><Route path="export" element={<Export />} /><Route path="settings" element={<Settings />} />
  <Route path="*" element={<Page title="Page not found">{null}</Page>} />
</Route></Routes></BrowserRouter></StrictMode>)
