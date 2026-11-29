import { useCallback, useEffect, useState } from "react";
import { api, mutation } from "./api";
import { uuid, type EntitySummary } from "./types";
import { Field, useToast } from "./ui";
import { saveQueue } from "./saveQueue";

interface Suggestion {
  id: string;
  category: "exchange" | "finding";
  kind: string;
  status: string;
  version: number;
  note: string;
  payload: Record<string, unknown>;
}
interface Props {
  caseId: string;
  entityId?: string;
  onChanged: () => void;
  entities?: EntitySummary[];
}
const kinds: Record<string, string> = {
  identity: "Identité candidate",
  contradiction: "Contradiction candidate",
  corroboration: "Corroboration candidate",
  search: "Correspondance locale",
  node: "Fiche proposée",
  assertion: "Assertion proposée",
};
const statuses: Record<string, string> = {
  pending: "À examiner", accepted: "Acceptée", rejected: "Rejetée", revised: "Révision demandée",
};
export function CoreSuggestions({ caseId, entityId, onChanged, entities = [] }: Props) {
  const [items, setItems] = useState<Suggestion[]>([]);
  const [target, setTarget] = useState(entityId || "");
  const [url, setUrl] = useState("");
  const [jobs, setJobs] = useState<Record<string, unknown>[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [journal, setJournal] = useState<Record<string, unknown>[]>([]);
  const toast = useToast();
  const base = "/cases/" + caseId + "/core";
  const load = useCallback(async () => {
    const [next, log, tasks] = await Promise.all([
      api<{ suggestions: Suggestion[] }>(base + "/suggestions" + (entityId ? "?entity_id=" + entityId : "")),
      api<Record<string, unknown>[]>(base + "/log"),
      api<Record<string, unknown>[]>(base + "/jobs"),
    ]);
    setItems(next.suggestions);
    setJournal(log);
    setJobs(tasks);
  }, [base, entityId]);
  useEffect(() => {
    setTarget(entityId || "");
    setError("");
    void load().catch((failure: Error) => setError(failure.message));
  }, [entityId, load]);
  async function perform(operation: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await operation();
      await load();
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function run(action: string) {
    await perform(async () => {
      await saveQueue.flushAll();
      if (saveQueue.pendingCount()) throw new Error("Enregistrez les modifications en attente avant l’analyse.");
      const result = await mutation<{ created: number; matches: number; blocked: boolean; queued?: boolean; message?: string }>(
        base + "/entities/" + target + "/run", { action, url: action === "collect" ? url || null : null, mutation_id: uuid() });
      toast(result.blocked || result.queued ? result.message || "Collecte déjà en attente." : result.matches + " résultat(s), " + result.created + " nouvelle(s) suggestion(s).");
    });
  }
  return <section className="core-panel" aria-label="Suggestions OSINT Core">
    <h2>Suggestions Core</h2>
    <p className="muted">Examinez les propositions et leurs sources avant d’enrichir le dossier.</p>
    {!entityId && <Field label="Fiche à examiner"><select value={target} onChange={event => setTarget(event.target.value)}>
      <option value="">Choisir une fiche</option>
      {entities.map(entity => <option key={entity.id} value={entity.id}>{entity.title}</option>)}
    </select></Field>}
    <Field label="URL à collecter via Tor"><input type="url" value={url} maxLength={4000}
      placeholder="https://…" onChange={event => setUrl(event.target.value)} /></Field>
    <div className="core-actions">
      <button disabled={busy || !target} onClick={() => void run("search")}>Rechercher dans le dossier</button>
      <button disabled={busy || !target} onClick={() => void run("analyze")}>Recouper cette fiche</button>
      <button disabled={busy || !target} onClick={() => void run("collect")}>Collecter via Tor</button>
      <button disabled={busy} onClick={() => void perform(load)}>Actualiser</button>
    </div>
    {!entityId && <Field label="Importer un échange Core JSON"><input type="file" accept=".json,application/json" disabled={busy}
      onChange={event => {
        const file = event.target.files?.[0];
        if (!file) return;
        event.target.value = "";
        void perform(async () => {
          if (file.size > 12 * 1024 * 1024) throw new Error("Le lot dépasse 12 Mio.");
          const exchange: unknown = JSON.parse(await file.text());
          const result = await mutation<{ created: number; replayed: boolean }>(base + "/exchanges",
            { exchange, mutation_id: uuid() });
          toast(result.replayed ? "Lot déjà reçu." : result.created + " proposition(s) à examiner.");
        });
      }} /></Field>}
    {error && <div className="notice warning" role="alert">{error}</div>}
    {!items.length && <p className="muted">Aucune proposition dans cette file.</p>}
    {items.map(item => <SuggestionReview key={item.id} item={item} disabled={busy} onDecision={async (status, note) => {
      await perform(async () => {
        await mutation(base + "/" + item.category + "/" + item.id + "/decision",
          { mutation_id: uuid(), expected_version: item.version, status, note });
        onChanged();
        toast("Décision enregistrée.");
      });
    }} />)}
    <details><summary>Collectes du dossier</summary>
      {jobs.map(job => <div key={String(job.id)} className="core-suggestion">
        <strong>{String(job.status)}</strong><p>{String(job.url)}</p>
        {job.error ? <p>{String(job.error)}</p> : null}
      </div>)}
      {!jobs.length && <p className="muted">Aucune collecte.</p>}
    </details>
    <details><summary>Journal de synchronisation</summary>
      {journal.map((entry, index) => <pre key={index}>{JSON.stringify(entry, null, 2)}</pre>)}
    </details>
  </section>;
}
function SuggestionReview({ item, disabled, onDecision }: {
  item: Suggestion; disabled: boolean; onDecision: (status: string, note: string) => Promise<void>;
}) {
  const [note, setNote] = useState(item.note);
  const [expanded, setExpanded] = useState(false);
  const payload = item.payload;
  return <article className="core-suggestion">
    <header><strong>{kinds[item.kind] || item.kind}</strong>
      <span className={"core-status " + item.status}>{statuses[item.status]}</span></header>
    <p>{String(payload.label || payload.title || payload.predicate || payload.normalized_value ||
      (Array.isArray(payload.assertions) ? payload.assertions.join(" · ") : ""))}</p>
    {payload.layer === "hypothesis" && <span className="core-hypothesis">Hypothèse</span>}
    <button onClick={() => setExpanded(!expanded)} aria-expanded={expanded}>Sources et détails</button>
    {expanded && <pre>{JSON.stringify(payload, null, 2)}</pre>}
    <Field label="Note de revue"><textarea value={note} maxLength={10000} rows={2}
      onChange={event => setNote(event.target.value)} /></Field>
    <div className="core-actions">
      <button disabled={disabled || item.status === "accepted"} onClick={() => void onDecision("accepted", note)}>Accepter</button>
      <button disabled={disabled || item.status === "rejected"} onClick={() => void onDecision("rejected", note)}>Rejeter</button>
      <button disabled={disabled || !note.trim()} onClick={() => void onDecision("revised", note)}>Demander une révision</button>
    </div>
  </article>;
}
