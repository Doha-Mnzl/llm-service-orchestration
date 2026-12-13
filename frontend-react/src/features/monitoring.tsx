import { useEffect, useState } from 'react'
import { Background, Controls, Position, ReactFlow, type Node } from '@xyflow/react'
import { Activity, Boxes, Database, GitBranch, List, Network, RefreshCw, Server } from 'lucide-react'
import '@xyflow/react/dist/style.css'
import { api, directRead } from '../lib/api'
import './monitoring.css'

const services = ['sales', 'inventory', 'catalog'] as const
type Service = typeof services[number]
type Health = { status?: string; mock_services?: boolean; llm?: string; legacy_mode?: boolean }
type Probe = { response?: Health; ms?: number; error?: string }
const structure = [
  { id: 'orchestrator', title: 'Orchestrateur', x: 0, y: 120, icon: Network },
  { id: 'sales', title: 'Ventes', x: 215, y: 0, icon: Server },
  { id: 'inventory', title: 'Stocks', x: 215, y: 77, icon: Boxes },
  { id: 'catalog', title: 'Catalogue', x: 215, y: 154, icon: Database },
  { id: 'analysis', title: 'Analyse · RabbitMQ', x: 215, y: 255, icon: GitBranch },
  { id: 'analysis.underperforming', title: 'Sous-performance', x: 430, y: 212, icon: Activity },
  { id: 'analysis.replacements', title: 'Remplacements', x: 430, y: 292, icon: Activity },
  { id: 'postgres', title: 'PostgreSQL', x: 430, y: 77, icon: Database },
]
const links = [
  ...[...services, 'analysis'].map(s => ['orchestrator', s]),
  ...services.map(s => [s, 'postgres']),
  ...['analysis.underperforming','analysis.replacements'].map(q => ['analysis', q]),
].map(([source,target]) => ({ id: source + target, source, target, type:'smoothstep' }))
function label(raw?: string) {
  if (!raw || raw === 'unknown') return 'Inconnu'
  if (raw === 'unknown (RabbitMQ)') return 'État RabbitMQ inconnu'
  if (raw === 'ok' || raw === 'up') return 'Disponible'
  if (raw === 'up (mock)') return 'Disponible (simulé)'
  if (raw === 'no worker') return 'Aucun consommateur'
  if (raw.startsWith('down')) return raw.includes('RabbitMQ') ? 'RabbitMQ injoignable' : 'Indisponible'
  const count = /^up \((\d+) workers?\)$/.exec(raw)
  return count ? count[1] + (count[1] === '1' ? ' consommateur' : ' consommateurs') : raw
}
async function probe(service: Service | 'orchestrator'): Promise<Probe> {
  const start = performance.now()
  try { return {response: await api<Health>(service, '/health'), ms: Math.round(performance.now()-start)} }
  catch (error) { return {error: error instanceof Error ? error.message : 'Sonde indisponible'} }
}
async function inspect() {
  const [orchestrator, seen, direct] = await Promise.all([
    probe('orchestrator'),
    api<Record<string,string>>('orchestrator','/services/health').then(values => ({values, error: ''})).catch((error: Error) => ({values: {} as Record<string,string>, error: error.message})),
    directRead().catch(() => null),
  ])
  const checks: Record<string, Probe> = {orchestrator}
  if (direct) await Promise.all(services.map(async s => {checks[s] = await probe(s)}))
  return {seen, checks, direct, time: new Date()}
}

export default function Monitoring() {
  const [version, setVersion] = useState(0)
  const [result, setResult] = useState<Awaited<ReturnType<typeof inspect>>>()
  const [list, setList] = useState(() => window.matchMedia('(max-width: 600px)').matches)
  const [selected, setSelected] = useState('orchestrator')
  useEffect(() => {
    let active = true
    inspect().then(value => { if (active) setResult(value) })
    return () => { active = false }
  }, [version])
  const viewed = (id: string) => {
    if (id === 'postgres') return 'Sans sonde dédiée'
    if (id === 'orchestrator') return result?.checks.orchestrator.error ? 'Injoignable' : label(result?.checks.orchestrator.response?.status)
    return label(result?.seen.values[id])
  }
  const nodes: Node[] = structure.map(({id,title,x,y,icon: Icon}) => ({
    id, position:{x,y}, sourcePosition: Position.Right, targetPosition: Position.Left,
    ariaLabel: title + ', ' + viewed(id), className: selected === id ? 'chosen' : '',
    data: { label: <button className="map-node" aria-label={'Examiner ' + title} onClick={() => setSelected(id)}><Icon size={15}/><span>{title}<small data-available={['ok', 'up'].includes(id === 'orchestrator' ? result?.checks.orchestrator.response?.status ?? '' : result?.seen.values[id] ?? '')}>{viewed(id)}</small></span></button> },
  }))
  const current = structure.find(n => n.id === selected)!
  const check = result?.checks[selected]
  const h = result?.checks.orchestrator.response
  const readProbe = (id:string) => {
    const p = result?.checks[id]
    if (p?.error) return p.error
    if (p?.response) return label(p.response.status)
    if (services.some(s => s === id) && result?.direct === false) return 'Lecture directe désactivée'
    return '—'
  }
  return <section className="monitor-page">
    <div className="page-head"><div><h1>État du système</h1><p className="muted">Architecture des services et état des files d’analyse.</p></div>
      <button className="btn" disabled={!result} onClick={() => {setResult(undefined);setVersion(v=>v+1)}}><RefreshCw size={15}/>Actualiser</button></div>
    <div className="monitor-summary panel"><div><span>Orchestrateur</span><strong>{viewed('orchestrator')}</strong></div>
      <div><span>Services métier</span><strong>{h?.mock_services === true ? 'Simulés' : h?.mock_services === false ? 'Réels' : 'Mode inconnu'}</strong></div>
      <div><span>Moteur LLM déclaré</span><strong>{h?.llm ?? 'Inconnu'}</strong></div>
      <div><span>Dernière vérification</span><strong>{result?.time.toLocaleTimeString('fr-FR') ?? 'En cours…'}</strong></div></div>
    {result?.seen.error && <p className="notice" role="alert">Vue de l’orchestrateur indisponible · {result.seen.error}</p>}
    {result?.direct === null && <p className="notice">Configuration des sondes directes inaccessible.</p>}
    {result?.checks.catalog?.response?.legacy_mode && <p className="notice" role="alert">Mode de compatibilité du catalogue actif. Le catalogue accepte des décisions non authentifiées.</p>}
    <div className="monitor-workbench"><div className="panel monitor-map"><header><h2>Topologie des services</h2><button className="btn" onClick={()=>setList(!list)}>{list ? <GitBranch size={15}/> : <List size={15}/>} {list ? 'Vue graphique' : 'Vue en liste'}</button></header>
      {list ? <div className="monitor-table"><table><thead><tr><th>Service ou file</th><th>État observé</th><th>Sonde directe</th><th>Durée</th></tr></thead><tbody>{structure.map(n=>
        <tr key={n.id}><th><button onClick={()=>setSelected(n.id)}>{n.title}</button></th><td>{viewed(n.id)}</td><td>{readProbe(n.id)}</td><td>{result?.checks[n.id]?.ms != null ? result.checks[n.id].ms + ' ms' : '—'}</td></tr>)}</tbody></table></div> :
        <div className="monitor-canvas"><ReactFlow nodes={nodes} edges={links} fitView fitViewOptions={{padding:0.13,maxZoom:1.25}}
          minZoom={0.3} maxZoom={2} nodesDraggable={false} nodesConnectable={false} nodesFocusable={false} edgesFocusable={false}
          onNodeClick={(_,node)=>setSelected(node.id)}><Background gap={18} size={1}/><Controls showInteractive={false}/></ReactFlow></div>}
    </div>
    <section className="panel monitor-details" aria-live="polite"><h2 aria-label={'Détails · ' + current.title}>{current.title}</h2><dl>
      <div><dt>{selected==='orchestrator' ? 'Disponibilité' : 'Vue de l’orchestrateur'}</dt><dd>{viewed(selected)}</dd></div>
      <div><dt>Sonde directe</dt><dd>{readProbe(selected)}</dd></div>
      <div><dt>Durée de la sonde</dt><dd>{check?.ms != null ? check.ms + ' ms' : '—'}</dd></div>
      {selected.startsWith('analysis.') && <div><dt>File RabbitMQ</dt><dd>{selected}</dd></div>}</dl>
      <h3>Connexions</h3>
      <ul className="monitor-links">{links.filter(edge => edge.source === selected || edge.target === selected).map(edge => {
        const outgoing = edge.source === selected
        const neighbor = structure.find(node => node.id === (outgoing ? edge.target : edge.source))!
        return <li key={edge.id}><button onClick={() => setSelected(neighbor.id)}><span>{outgoing ? 'Vers' : 'Depuis'}</span>{neighbor.title}</button></li>
      })}</ul>
    </section></div>
  </section>
}
