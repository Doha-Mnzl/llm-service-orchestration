import { useId, useEffect, useState, type ReactNode } from "react";
import { Activity, ArrowDownRight, ArrowRight, ArrowUpRight, Boxes, CalendarDays, ChartNoAxesCombined, CircleAlert, ListFilter, PackageX, RefreshCw, ShieldCheck } from "lucide-react";
import { api, directRead, readMode } from "../../lib/api";
import "./dashboard.css";

type Service = "catalog" | "sales" | "inventory" | "orchestrator";
type Load<T> = { loading: true } | { loading: false; error: string } | { loading: false; data: T };
type Items<T> = { items: T[] };
type Category = { name: string; label: string };
type Sale = { product_id: string; name: string; category: string; revenue: number; units_sold: number; gross_margin: number; previous_revenue: number; trend_6m: number | null; margin_rate: number | null };
type Summary = Items<Sale> & { currency: string | null; start: string; end: string };
type Month = { month: string; revenue: number; gross_margin: number; units: number };
type Monthly = Items<Month> & { currency: string | null };
type Stock = { product_id: string; available: number | null; coverage_days: number | null; coverage_status: string };
type Alert = { product_id: string; name: string; since?: string | null; days_out?: number | null; quantity: number | null; coverage_days?: number | null; coverage_status?: string; reorder_point?: number };
type Alerts = Record<"stockout" | "critical" | "overstock", Alert[]>;
type Decision = { decision_id: number; action: string; decision_status: string; product_id: string; replacement_id: string | null };
type Filters = { period: number; category: string; product: string };
type Measure = "revenue" | "gross_margin" | "units";

const numbers = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 });
const percentages = new Intl.NumberFormat("fr-FR", { style: "percent", maximumFractionDigits: 1 });
const monthName = new Intl.DateTimeFormat("fr-FR", { month: "short", timeZone: "UTC" });
const labels: Record<string, string> = { stockout: "Rupture", critical: "Critique", overstock: "Surstock", ok: "Normal", no_demand: "Sans demande", missing_data: "Donnée manquante", approved: "Validée", refused: "Refusée", pending: "En attente", cancelled: "Annulée", replace: "Remplacer", remove: "Retirer", keep: "Conserver" };
const measures: Record<Measure, string> = { revenue: "CA", gross_margin: "Marge brute", units: "Unités" };
const currencyLabel = (code: string | null) => ({ MAD: "DH", EUR: "€", USD: "$" })[code ?? ""] ?? code ?? "devise non confirmée";
const num = (value?: number | null) => value == null ? "—" : numbers.format(value);
const pct = (value?: number | null) => value == null ? "—" : percentages.format(value);
const date = (value: string) => new Date(value + "T00:00:00Z").toLocaleDateString("fr-FR", { timeZone: "UTC" });

function query(path: string, params: Record<string, string | number>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value !== "") search.set(key, String(value));
  return search.size ? `${path}?${search}` : path;
}

// Key the visible result as well as the effect so changing a filter never paints the old scope.
function useRead<T>(service: Service, path: string): Load<T> {
  const key = service + path;
  const [result, setResult] = useState<{ key: string; value: Load<T> }>();
  useEffect(() => {
    let current = true;
    api<T>(service, path).then(
      data => { if (current) setResult({ key, value: { loading: false, data } }); },
      error => { if (current) setResult({ key, value: { loading: false, error: String(error.message || error) } }); },
    );
    return () => { current = false; };
  }, [key, service, path]);
  return result?.key === key ? result.value : { loading: true };
}

function Result<T>({ value, children }: { value: Load<T>; children: (data: T) => ReactNode }) {
  if (value.loading) return <p className="db-message" role="status">Chargement…</p>;
  if ("error" in value) return <p className="db-message db-warning" role="alert">Données indisponibles · {value.error}</p>;
  return children(value.data);
}

function Metrics({ summary, items }: { summary: Summary; items: Sale[] }) {
  if (!items.length) return <p className="db-message">Aucun produit ne correspond à ce filtre.</p>;
  const totals = items.reduce((sum, row) => ({
    revenue: sum.revenue + row.revenue, previous: sum.previous + row.previous_revenue,
    margin: sum.margin + row.gross_margin, units: sum.units + row.units_sold,
  }), { revenue: 0, previous: 0, margin: 0, units: 0 });
  const diff = totals.previous ? (totals.revenue - totals.previous) / totals.previous : null;
  const ChangeIcon = diff !== null && diff < 0 ? ArrowDownRight : ArrowUpRight;
  return <>
    <dl className="db-kpis">
      <div><dt>Chiffre d’affaires</dt><dd>{num(totals.revenue)} <small>{summary.currency && currencyLabel(summary.currency)}</small></dd>
        {diff !== null && <span className={diff < 0 ? "db-down" : "db-up"}><ChangeIcon size={13} />{pct(diff)} <span className="muted">sur la période précédente</span></span>}</div>
      <div><dt>Marge brute</dt><dd>{num(totals.margin)} <small>{summary.currency && currencyLabel(summary.currency)}</small></dd></div>
      <div><dt>Taux de marge pondéré</dt><dd>{pct(totals.revenue ? totals.margin / totals.revenue : null)}</dd></div>
      <div><dt>Unités vendues</dt><dd>{num(totals.units)}</dd></div>
    </dl>
    <p className="db-period"><CalendarDays size={14} />Du {date(summary.start)} au {date(summary.end)} · Montants en {currencyLabel(summary.currency)}</p>
  </>;
}

function SalesChart({ data, measure }: { data: Monthly; measure: Measure }) {
  const fillId = useId();
  const [selected, setSelected] = useState<string>();
  if (!data.items.some(row => row.units > 0)) return <p className="db-message">Aucune vente sur les 12 derniers mois pour ce filtre.</p>;
  const values = data.items.map(row => row[measure]);
  const low = Math.min(0, ...values), high = Math.max(0, ...values);
  const scale = high - low || 1;
  const top = 15, bottom = 149, left = 8, right = 536;
  const y = (n: number) => bottom - (bottom - top) * (n - low) / scale;
  const points = data.items.map((row, index) => ({
    ...row, x: values.length === 1 ? (left + right) / 2 : left + (right - left) * index / (values.length - 1), y: y(row[measure]),
  }));
  const active = points.find(p => p.month === selected) ?? points[points.length - 1];
  const path = points.reduce((curve, point, index) => {
    if (index === 0) return `M${point.x},${point.y}`;
    const previous = points[index - 1];
    const mid = (previous.x + point.x) / 2;
    return curve + ` C${mid},${previous.y} ${mid},${point.y} ${point.x},${point.y}`;
  }, "");
  const unit = measure === "units" ? "unités" : currencyLabel(data.currency);
  const ticks = high === low ? [0] : [high, (high + low) / 2, low];
  return <>
    <div className="db-chart-readout"><strong>{num(active[measure])} <small>{unit}</small></strong><span>{active.month}</span></div>
    <div className="db-chart">
      <div className="db-y" aria-hidden="true">{ticks.map(t => <span key={t} style={{ top: `${y(t) / 160 * 100}%` }}>{num(t)}</span>)}</div>
      <div className="db-plot">
        <svg viewBox="0 0 544 160" preserveAspectRatio="none" role="img" aria-label={`${measures[measure]} par mois, en ${unit}`}>
          <defs><linearGradient id={fillId} x2="0" y2="1">
            <stop stopColor="var(--series)" stopOpacity=".24"/><stop offset="1" stopColor="var(--series)" stopOpacity="0"/>
          </linearGradient></defs>
          <path d={`${path} L${points[points.length - 1].x},${y(0)} L${points[0].x},${y(0)} Z`} fill={`url(#${fillId})`}/>
          {ticks.map(t => <line key={t} x1={left} x2={right} y1={y(t)} y2={y(t)} stroke="var(--border)" strokeDasharray="3 5" />)}
          <path d={path} fill="none" stroke="var(--series)" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
          <line x1={active.x} x2={active.x} y1={top} y2={bottom} stroke="var(--series)" strokeOpacity=".55" strokeDasharray="3 4"/>
        </svg>
        <span className="db-dot" style={{left:`${active.x/544*100}%`,top:`${active.y/160*100}%`}}/>
        <div className="db-chart-hits">{points.map(p => <button type="button" key={p.month} aria-label={`${p.month}, ${num(p[measure])} ${unit}`} onFocus={() => setSelected(p.month)} onPointerEnter={() => setSelected(p.month)} onClick={() => setSelected(p.month)}/>)}</div>
        <div className="db-months">{points.filter((_, i) => i === 0 || i === points.length-1 || (i % 2 === 0 && i < points.length-2)).map(p => <span key={p.month} style={{left:`${p.x/544*100}%`}}>{monthName.format(new Date(p.month + "-01T00:00:00Z"))}</span>)}</div>
      </div>
    </div>
    <details className="db-details"><summary>Voir les données du graphique</summary><div className="db-scroll"><table><thead><tr><th>Mois</th><th>Unités</th><th>CA ({currencyLabel(data.currency)})</th><th>Marge brute ({currencyLabel(data.currency)})</th></tr></thead><tbody>{data.items.map(row => <tr key={row.month}><th>{row.month}</th><td>{num(row.units)}</td><td>{num(row.revenue)}</td><td>{num(row.gross_margin)}</td></tr>)}</tbody></table></div></details>
  </>;
}

const alertKinds = [
  { key: "stockout", label: "Ruptures", icon: PackageX },
  { key: "critical", label: "Stocks critiques", icon: CircleAlert },
  { key: "overstock", label: "Surstocks et sans demande", icon: Boxes },
] as const;

function AlertList({ alerts }: { alerts: Alerts }) {
  return <div className="db-alerts">{alertKinds.map(({key, label, icon: Icon}) => <details key={key}>
    <summary><Icon size={17} /><span>{label}</span><strong>{num(alerts[key].length)}</strong></summary>
    {alerts[key].length === 0 ? <p className="db-message">Aucun produit concerné.</p> : <ul>{alerts[key].map(a => <li key={a.product_id}>
      <strong>{a.name}</strong><span>{a.product_id}</span>
      {key === "stockout" ? <span>Depuis le {a.since ? date(a.since) : "—"} · {num(a.days_out)} j de rupture</span> :
        <span>Disponible {num(a.quantity)} · Couverture {a.coverage_status === "no_demand" ? "sans demande" : num(a.coverage_days) + " j"}{key === "critical" && ` · Seuil ${num(a.reorder_point)}`}</span>}
    </li>)}</ul>}
  </details>)}</div>;
}

function Watchlist({ summary, items, stocks }: { summary: Summary; items: Sale[]; stocks: Load<Items<Stock>> }) {
  const byId = new Map("data" in stocks ? stocks.data.items.map(s => [s.product_id, s]) : []);
  const sorted = [...items].sort((a,b) => (a.trend_6m ?? Infinity) - (b.trend_6m ?? Infinity));
  return <>
    {"error" in stocks && <p className="db-message db-warning" role="alert">Stocks indisponibles · {stocks.error}. Les ventes restent consultables.</p>}
    {stocks.loading && <p className="db-message" role="status">Chargement des stocks…</p>}
    {!sorted.length ? <p className="db-message">Aucun produit pour ces filtres.</p> : <div className="db-scroll db-products" tabIndex={0} role="region" aria-label="Produits à surveiller"><table>
      <thead><tr>{["Produit", "Catégorie", "CA (" + currencyLabel(summary.currency) + ")", "Taux de marge", "Tendance 6 mois", "Stock disponible", "Couverture (j)", "État du stock"].map(h => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{sorted.map(row => { const stock = byId.get(row.product_id); return <tr key={row.product_id}>
        <th scope="row">{row.name}<small>{row.product_id}</small></th><td>{row.category}</td><td>{num(row.revenue)}</td><td>{pct(row.margin_rate)}</td><td>{pct(row.trend_6m)}</td><td>{num(stock?.available)}</td><td>{num(stock?.coverage_days)}</td><td>{stock ? labels[stock.coverage_status] ?? stock.coverage_status : "—"}</td>
      </tr>; })}</tbody>
    </table></div>}
  </>;
}

function LiveDashboard({ filters, setFilters }: { filters: Filters; setFilters: (v: Filters) => void }) {
  const { period, category, product } = filters;
  const [measure, setMeasure] = useState<Measure>("revenue");
  const categories = useRead<Category[]>("catalog", "/catalog/categories");
  const summary = useRead<Summary>("sales", query("/sales/summary", {period_months: period, category}));
  const monthly = useRead<Monthly>("sales", query("/sales/monthly", {months: 12, category, product_id: product}));
  const stocks = useRead<Items<Stock>>("inventory", query("/stocks", {category}));
  const alerts = useRead<Alerts>("inventory", "/stocks/alerts?kind=all");
  const pending = useRead<unknown[]>("orchestrator", "/actions/pending");
  const decisions = useRead<Items<Decision>>("catalog", "/decisions?limit=5");
  const selected = (data: Summary) => product ? data.items.filter(row => row.product_id === product) : data.items;
  return <>
    <div className="db-filters" role="group" aria-label="Filtres du tableau de bord">
      <ListFilter size={17} aria-hidden="true" />
      <label>Période<select aria-label="Période" value={period} onChange={e => setFilters({...filters, period: Number(e.target.value)})}>{[1,3,6,12].map(n => <option key={n} value={n}>{n} mois</option>)}</select></label>
      <label>Catégorie<select aria-label="Catégorie" value={category} onChange={e => setFilters({...filters, category: e.target.value, product: ""})}><option value="">Toutes les catégories</option>{"data" in categories && categories.data.map(c => <option key={c.name} value={c.name}>{c.label || c.name}</option>)}</select></label>
      <label>Produit<select aria-label="Produit" value={product} onChange={e => setFilters({...filters, product: e.target.value})}><option value="">Tous les produits</option>{"data" in summary && summary.data.items.map(row => <option key={row.product_id} value={row.product_id}>{row.product_id} — {row.name}</option>)}</select></label>
    </div>
    {"error" in categories && <p className="db-warning">Catégories indisponibles · {categories.error}</p>}
    <div className="db-grid">
      <section className="panel db-card"><header><div><ChartNoAxesCombined size={16}/><h2>Évolution sur 12 mois</h2></div><div className="db-switch" aria-label="Indicateur du graphique">{(Object.keys(measures) as Measure[]).map(m => <button type="button" aria-pressed={measure===m} key={m} onClick={() => setMeasure(m)}>{measures[m]}</button>)}</div></header>
        <Result value={summary}>{s => <Metrics summary={s} items={selected(s)} />}</Result>
        <Result value={monthly}>{data => <SalesChart data={data} measure={measure}/>}</Result></section>
      <section className="panel db-card"><header><div><CircleAlert size={16}/><h2>Alertes de stock</h2></div></header><p className="db-caption">Tous les produits, toutes catégories confondues.</p><Result value={alerts}>{data => <AlertList alerts={data}/>}</Result></section>
    </div>
    <section className="panel db-card"><header><div><Activity size={16}/><h2>Produits à surveiller</h2></div></header><p className="db-caption">Trois derniers mois comparés aux trois précédents, par baisse des ventes.</p><Result value={summary}>{s => <Watchlist summary={s} items={selected(s)} stocks={stocks}/>}</Result></section>
    <section className="panel db-card"><header><div><ShieldCheck size={16}/><h2>Recommandations</h2></div><a href="/decisions">Ouvrir les décisions <ArrowRight size={14}/></a></header>
      <div className="db-recommend"><div><h3>Propositions en attente</h3><Result value={pending}>{data => <strong>{num(data.length)}</strong>}</Result></div>
      <div><h3>Dernières décisions</h3><Result value={decisions}>{data => data.items.length ? <ul>{data.items.map(d => <li key={d.decision_id}><b>{labels[d.decision_status] ?? d.decision_status}</b> · {labels[d.action] ?? d.action} {d.product_id}{d.replacement_id && ` → ${d.replacement_id}`}</li>)}</ul> : <p>Aucune décision enregistrée.</p>}</Result></div></div>
    </section>
  </>;
}

export function TraceRocketReportsDashboard() {
  const [filters, setFilters] = useState<Filters>({period: 1, category: "", product: ""});
  const [version, setVersion] = useState(0);
  const [gate, setGate] = useState<{version: number; state: "ready" | "mock" | "unknown" | "disabled"}>();
  useEffect(() => {
    let current = true;
    Promise.all([readMode(), directRead()]).then(([mode, allowed]) => {
      if (current) setGate({version, state: mode === true ? "mock" : mode !== false ? "unknown" : allowed ? "ready" : "disabled"});
    }).catch(() => { if (current) setGate({version, state: "unknown"}); });
    return () => { current = false; };
  }, [version]);
  const state = gate?.version === version ? gate.state : "loading";
  return <div className="db-page"><div className="page-head db-head"><div><h1>Tableau de bord</h1><p className="muted">Ventes, marges et disponibilité des produits.</p></div><button type="button" className="btn" onClick={() => setVersion(v => v+1)} disabled={state === "loading"}><RefreshCw size={15}/>Actualiser</button></div>
    {state === "ready" ? <LiveDashboard filters={filters} setFilters={setFilters}/> :
      <p className="notice" role="status">{state === "loading" ? "Vérification du mode de l’orchestrateur…" : state === "mock" ? "Mode simulé. Les indicateurs réels sont masqués." : state === "disabled" ? "La lecture directe des services est désactivée. Consultez les indicateurs dans l’assistant." : "Mode de l’orchestrateur inconnu. Les indicateurs seront disponibles dès confirmation du mode réel."}</p>}
  </div>;
}

export default TraceRocketReportsDashboard;
