import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  Activity, ArrowDownUp, ChartNoAxesCombined,
  ChevronDown, TrendingUp, Boxes, Search, ListChecks, Layers3, LoaderCircle, PackageSearch, Workflow,
} from "lucide-react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, readMode } from "../../lib/api";
import { DecisionCard, getOrigin, rememberOrigin, type PendingAction } from "../../features/decisions";
import { Button } from "./button";
import { PromptInput } from "./ai-chat-input";
import "./chat.css";

interface TraceEntry {
  tool: string;
  args: Record<string, unknown>;
  status: "ok" | "rejected" | "failed" | "pending_validation";
  attempts: number;
  duration_ms: number;
  detail?: string | null;
}

interface ChatResponse {
  answer: string;
  status: "ok" | "partial" | "stopped" | "error";
  llm: string;
  trace: TraceEntry[];
  warnings: string[];
  pending_actions: PendingAction[];
}

interface Turn {
  id: string;
  question: string;
  origin?: boolean | null;
  response?: ChatResponse;
  error?: string;
}

const sessionKey = "smartretail.chat.v1";
const listeners = new Set<() => void>();
let busy = false;

function restoreTurns(): Turn[] {
  try {
    const stored: Turn[] = JSON.parse(sessionStorage.getItem(sessionKey) || "[]");
    return stored.filter(turn => typeof turn?.question === "string" && typeof turn.id === "string")
      .map(turn => turn.response || turn.error ? turn : {
        ...turn, error: "La page a été rechargée pendant l’analyse. Sa réponse est inconnue. Consultez les propositions en attente avant de relancer la question.",
      });
  } catch {
    return [];
  }
}

let turns = restoreTurns();

function publish(nextTurns: Turn[]) {
  turns = nextTurns;
  try { sessionStorage.setItem(sessionKey, JSON.stringify(turns)); } catch { /* The conversation remains available within this tab. */ }
  listeners.forEach(listener => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

async function sendQuestion(question: string) {
  const prompt = question.trim();
  if (!prompt || prompt.length > 1000 || busy) return;
  const turn = { id: crypto.randomUUID(), question: prompt };
  busy = true;
  publish([...turns, turn]);
  let finished: Turn;
  try {
    const before = await readMode();
    const response = await api<ChatResponse>("orchestrator", "/chat", { message: prompt });
    const after = await readMode();
    const origin = before === after ? before : null;
    for (const action of response.pending_actions ?? []) rememberOrigin(action.action_id, origin);
    finished = { ...turn, response, origin };
  } catch (error) {
    const detail = error instanceof Error ? error.message : "Erreur réseau";
    finished = { ...turn, error: `La réponse de l’orchestrateur est indisponible. ${detail}` };
  } finally {
    busy = false;
  }
  publish(turns.map(item => item.id === turn.id ? finished : item));
}

const suggestions = [
  { icon: ChartNoAxesCombined, label: "Ventes et marge", question: "Quelles sont les ventes et la marge du mois ?" },
  { icon: Layers3, label: "Ruptures et surstocks", question: "Quels produits sont en rupture ou en surstock ?" },
  { icon: ArrowDownUp, label: "Produits à retirer", question: "Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ?" },
  { icon: PackageSearch, label: "Catalogue fournisseurs", question: "Cherche des câbles dans le catalogue fournisseurs" },
  { icon: TrendingUp, label: "Tendance des ventes", question: "Comment les ventes ont-elles évolué au cours des douze derniers mois ?" },
  { icon: Boxes, label: "Stock disponible", question: "Quelles quantités sont disponibles dans le stock actuel ?" },
  { icon: Search, label: "Remplacements", question: "Quels remplacements sont disponibles pour les produits en baisse ?" },
  { icon: ListChecks, label: "Produits en baisse", question: "Quels produits ont enregistré les plus fortes baisses de ventes ?" },
];

const traceLabels = {
  ok: "Réussi", rejected: "Refusé par le contrôle", failed: "Échec", pending_validation: "En attente de validation",
};
const toolLabels: Record<string, string> = {
  get_sales_summary: "Synthèse des ventes", get_sales_trend: "Évolution des ventes",
  get_stock_levels: "Niveaux de stock", get_stock_alerts: "Alertes de stock",
  find_underperforming_products: "Produits peu performants", find_replacements: "Remplacements",
  search_supplier_catalog: "Catalogue fournisseurs", record_decision: "Enregistrer une décision",
};
const statusLabels = { ok: "Analyse terminée", partial: "Réponse partielle", stopped: "Analyse arrêtée", error: "Échec de l’analyse" };

function ToolTrace({ response }: { response: ChatResponse }) {
  const entries = response.trace ?? [];
  return <details className="chat-trace" open={response.status !== "ok"}>
    <summary><Workflow size={16} aria-hidden="true" /> Appels aux services <span>{entries.length}</span><ChevronDown size={15} aria-hidden="true" /></summary>
    {entries.length > 0 ? <ol>{entries.map((entry, index) => <li key={index}>
      <div className="chat-trace-title"><strong>{toolLabels[entry.tool] ?? entry.tool}</strong><span>{traceLabels[entry.status] ?? entry.status}</span></div>
      <div className="chat-trace-meta">{entry.tool} · {entry.attempts} tentative{entry.attempts > 1 ? "s" : ""} · {entry.duration_ms} ms</div>
      {entry.detail && <p>{entry.detail}</p>}
    </li>)}</ol> : <p>Aucun service appelé.</p>}
    <small>Moteur LLM · {response.llm} / {statusLabels[response.status]}</small>
  </details>;
}

function ConversationTurn({ turn, latest }: { turn: Turn; latest: boolean }) {
  const { response } = turn;
  return <article className="chat-turn">
    <p className="chat-question">{turn.question}</p>
    {latest && <div className="chat-signal" aria-hidden="true"
      data-state={turn.error ? "error" : response?.status ?? "pending"} />}
    {turn.error ? <p className="notice" role="alert">{turn.error}</p>
      : !response ? <p className="chat-loading" role="status"><LoaderCircle size={17} />Analyse en cours…</p>
      : <div className="chat-answer">
        <header><span className="chat-answer-mark"><Activity size={16} /></span><strong>SmartRetail</strong>
          <span>{turn.origin === true ? "Réponse simulée" : turn.origin === false ? "Services réels" : "Provenance inconnue"}</span>
        </header>
        {(response.status !== "ok" || !!response.warnings?.length) && <div className="notice" role="status">
          <strong>{statusLabels[response.status]}</strong>
          {response.warnings?.map((warning, index) => <p key={index}>{warning}</p>)}
        </div>}
        <div className="chat-prose"><Markdown remarkPlugins={[remarkGfm]} skipHtml disallowedElements={["img"]}>{response.answer || "Réponse vide."}</Markdown></div>
        <ToolTrace response={response} />
        {response.pending_actions?.map(action => <DecisionCard key={action.action_id} action={action} origin={getOrigin(action.action_id)} />)}
      </div>}
  </article>;
}

function Composer({ onSend, pending }: { onSend: (question: string) => void; pending: boolean }) {
  return <PromptInput onSubmit={onSend} pending={pending} maxLength={1000}
    models={[]} efforts={[]} maxAttachments={0} placeholder="Posez une question sur votre activité…" />;
}

export default function RuixenMoonChat() {
  const conversation = useSyncExternalStore(subscribe, () => turns);
  const [mode, setMode] = useState<boolean | null | undefined>();
  const latest = useRef<HTMLDivElement>(null);
  const sentHere = useRef(false);
  const hasConversation = conversation.length > 0;
  useEffect(() => {
    let alive = true;
    readMode().then(value => { if (alive) setMode(value); }).catch(() => { if (alive) setMode(null); });
    return () => { alive = false; };
  }, [conversation.length, busy]);

  useEffect(() => {
    if (sentHere.current) latest.current?.scrollIntoView({ block: "nearest" });
  }, [conversation]);

  function send(question: string) {
    sentHere.current = true;
    void sendQuestion(question);
  }

  return <div className={`chat-page ${hasConversation ? "chat-active" : "chat-welcome"}`}>
    {mode === true && <p className="notice chat-mode" role="status">Mode simulé · Les réponses utilisent des données fictives. Les décisions restent simulées.</p>}
    {!hasConversation ? <>
      <section className="moon-stage relative flex w-full flex-col items-center bg-cover bg-fixed bg-center" aria-labelledby="chat-title">
        <div className="flex w-full flex-1 flex-col items-center justify-center px-3 text-center">
          <h1 className="text-4xl font-semibold text-white drop-shadow-sm" id="chat-title">Assistant SmartRetail</h1>
          <p className="mt-2 text-neutral-200">Interrogez vos ventes, vos stocks et votre catalogue.</p>
        </div>
        <div className="mb-[20vh] w-full max-w-3xl">
          <Composer onSend={send} pending={busy} />
          <div className="moon-prompts mt-6 flex flex-wrap items-center justify-center gap-3" role="group" aria-label="Suggestions métier">
            {suggestions.map(({ icon: Icon, label, question }) =>
              <Button type="button" variant="outline" key={label} title={question} onClick={() => send(question)}>
                <Icon size={15} aria-hidden="true" />{label}
              </Button>)}
          </div>
        </div>
        <small className="absolute bottom-2 right-3 rounded bg-black/60 px-2 py-1 text-xs text-neutral-300" role="status">
          {mode === undefined ? "Vérification…" : mode === null ? "Mode inconnu" : mode ? "Mode simulé" : "Services réels"}
        </small>
      </section>
    </> : <div className="chat-thread">
      <h1>Assistant commercial</h1>
      <div className="chat-transcript" aria-label="Conversation">
        {conversation.map((turn, i) => <ConversationTurn key={turn.id} turn={turn} latest={i === conversation.length - 1} />)}
      </div>
      <div className="chat-end" ref={latest}><Composer onSend={send} pending={busy} /></div>
    </div>}
  </div>;
}
