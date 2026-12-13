import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity, ChartNoAxesCombined, CheckCheck, ChevronRight, Menu, MessageSquareText, Moon, PanelLeftClose, Sun, X } from 'lucide-react'
import '@fontsource-variable/geist'
import '@fontsource-variable/geist-mono'
import './index.css'

const Assistant = lazy(() => import('./components/ui/ruixen-moon-chat'))
const Dashboard = lazy(() => import('./components/ui/tracerocket-reports-dashboard'))
const Decisions = lazy(() => import('./features/decisions').then(m => ({default: m.DecisionsPage})))
const Monitoring = lazy(() => import('./features/monitoring'))
const pages = [
  { path: '/assistant', label: 'Assistant', icon: MessageSquareText, component: Assistant },
  { path: '/dashboard', label: 'Tableau de bord', icon: ChartNoAxesCombined, component: Dashboard },
  { path: '/decisions', label: 'Décisions', icon: CheckCheck, component: Decisions },
  { path: '/monitoring', label: 'Monitoring', icon: Activity, component: Monitoring },
]

function App() {
  const [path, setPath] = useState(window.location.pathname)
  const [mobileMenu, setMobileMenu] = useState(false)
  const menuToggle = useRef<HTMLButtonElement>(null)
  const sidebar = useRef<HTMLElement>(null)
  function closeMenu() {
    setMobileMenu(false)
    menuToggle.current?.focus()
  }
  useEffect(() => {
    if (!mobileMenu) return
    sidebar.current?.querySelector<HTMLButtonElement>('.mobile-close')?.focus()
    const trapFocus = (event: KeyboardEvent) => {
      if (event.key !== 'Tab') return
      const controls = Array.from(sidebar.current?.querySelectorAll<HTMLElement>('a, button') ?? [])
        .filter(control => control.offsetParent !== null)
      const first = controls[0], last = controls[controls.length - 1]
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus() }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
    }
    const desktop = matchMedia('(min-width: 801px)')
    const resize = () => { if (desktop.matches) setMobileMenu(false) }
    desktop.addEventListener('change', resize)
    document.addEventListener('keydown', trapFocus)
    return () => {
      desktop.removeEventListener('change', resize)
      document.removeEventListener('keydown', trapFocus)
    }
  }, [mobileMenu])
  const [compact, setCompact] = useState(false)
  const [light, setLight] = useState(() => localStorage.getItem('smartretail.theme') === 'light')
  const page = pages.find(p => p.path === path) ?? (path === '/' ? pages[0] : undefined)
  const Page = page?.component

  useEffect(() => {
    document.documentElement.dataset.theme = light ? 'light' : 'dark'
    document.documentElement.classList.toggle('dark', !light)
    localStorage.setItem('smartretail.theme', light ? 'light' : 'dark')
  }, [light])
  useEffect(() => {
    const change = () => { setPath(window.location.pathname); setMobileMenu(false); window.scrollTo(0, 0); document.getElementById('contenu')?.focus({preventScroll: true}) }
    const navigate = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
      const anchor = (event.target as HTMLElement).closest?.('a')
      if (!anchor || anchor.target || anchor.origin !== location.origin || !pages.some(p => p.path === anchor.pathname)) return
      event.preventDefault()
      if (location.pathname !== anchor.pathname) history.pushState({}, '', anchor.href)
      change()
    }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape' && sidebar.current?.contains(document.activeElement)) closeMenu() }
    window.addEventListener('popstate', change)
    document.addEventListener('click', navigate)
    document.addEventListener('keydown', escape)
    return () => {
      window.removeEventListener('popstate', change)
      document.removeEventListener('click', navigate)
      document.removeEventListener('keydown', escape)
    }
  }, [])
  useEffect(() => { document.title = (page?.label ?? 'Page introuvable') + ' · SmartRetail' }, [page])
  return <div className={'workspace' + (compact ? ' compact' : '') + (mobileMenu ? ' menu-open' : '')}>
    <a href="#contenu" className="skip">Aller au contenu</a>
    {mobileMenu && <button aria-label="Fermer la navigation" className="nav-shade" onClick={closeMenu}/>}
    <aside ref={sidebar} className="app-sidebar" aria-label="Navigation latérale">
      <a className="brand" href="/assistant" aria-label="SmartRetail Observatory, assistant"><img src="/smartretail.svg" alt="" width="33" height="33"/><span>SmartRetail<small>Observatory</small></span></a>
      <button className="mobile-close icon-btn" aria-label="Fermer le menu" onClick={closeMenu}><X/></button>
      <nav aria-label="Navigation principale">{pages.map(p =>
        <a key={p.path} title={p.label} href={p.path} aria-current={page === p ? 'page' : undefined}><p.icon size={18}/><span>{p.label}</span></a>)}</nav>
      <div className="sidebar-bottom">
        <button onClick={() => setLight(v => !v)} title={light ? 'Mode sombre' : 'Mode clair'}>{light ? <Moon/> : <Sun/>}<span>{light ? 'Mode sombre' : 'Mode clair'}</span></button>
        <button className="collapse-control" onClick={() => setCompact(v => !v)} title={compact ? 'Étendre la navigation' : 'Réduire la navigation'}><PanelLeftClose/><span>Réduire le menu</span></button>
      </div>
    </aside>
    <div className="app-body">
      <header className="app-top"><button ref={menuToggle} className="mobile-toggle icon-btn" onClick={() => setMobileMenu(true)} aria-label="Ouvrir la navigation" aria-expanded={mobileMenu}><Menu/></button><span>Observatory</span><ChevronRight size={13}/><strong>{page?.label ?? 'Page introuvable'}</strong></header>
      <main id="contenu" tabIndex={-1}><Suspense fallback={<p role="status" className="loading">Chargement…</p>}>{Page ? <Page/> : <div className="page-wrap"><h1>Page introuvable</h1><a href="/assistant">Ouvrir l’Assistant</a></div>}</Suspense></main>
    </div>
  </div>
}
createRoot(document.getElementById('root')!).render(<App/>)
