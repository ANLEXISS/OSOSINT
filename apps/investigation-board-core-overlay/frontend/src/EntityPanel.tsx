import { useEffect, useState } from "react";
import {
  X,
  Plus,
  Trash2,
  ArrowUp,
  ArrowDown,
  Paperclip,
  ListChecks,
  MessageSquare,
  Link2,
  History,
  ChevronRight,
  FileText,
} from "lucide-react";
import { api, mutation } from "./api";
import { saveQueue, useSaveEntry } from "./saveQueue";
import { CoreSuggestions } from "./CoreSuggestions";
import { Comments } from "./Comments";
import { DocumentList } from "./Documents";
import { SourcesEditor } from "./SourcesEditor";
import {
  EntityIcon,
  Empty,
  Field,
  SaveFeedback,
  Spinner,
  TagsEditor,
  useToast,
} from "./ui";
import {
  displayDate,
  entityLabels,
  priorityLabels,
  relationStatusLabels,
  uuid,
  type Activity,
  type Checklist,
  type DocumentRecord,
  type EntityDetail,
  type EntitySummary,
  type Relation,
} from "./types";

interface Props {
  caseId: string;
  entityId: string;
  initialTab: string;
  entities: EntitySummary[];
  documents: DocumentRecord[];
  relations: Relation[];
  uploadLimit: number;
  onClose: () => void;
  onOpen: (id: string, tab?: string) => void;
  onRelation: (relation: Relation) => void;
  onNewRelation: (source: string) => void;
  onChanged: () => void;
  onDeleted: (id: string) => void;
}
export function EntityPanel(props: Props) {
  const {
    caseId,
    entityId,
    initialTab,
    entities,
    documents,
    relations,
    uploadLimit,
    onClose,
    onOpen,
    onRelation,
    onNewRelation,
    onChanged,
    onDeleted,
  } = props;
  const key = "entity:" + entityId;
  useSaveEntry(key);
  const [tab, setTab] = useState(initialTab),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [confirmDelete, setConfirmDelete] = useState(false);
  const toast = useToast();
  useEffect(() => {
    let active = true;
    api<EntityDetail>("/entities/" + entityId)
      .then((value) => {
        if (!active) return;
        if (value.investigation_id !== caseId) {
          setError("Cette fiche appartient à une autre enquête.");
          return;
        }
        saveQueue.seed("entity", value, caseId);
        setLoading(false);
      })
      .catch((failure) => {
        if (active)
          setError(
            failure instanceof Error ? failure.message : "Fiche indisponible",
          );
      });
    return () => {
      active = false;
    };
  }, [entityId, caseId]);
  useEffect(() => setTab(initialTab), [initialTab]);
  const current = saveQueue.draft<EntityDetail>(key);
  const patch = (fields: Record<string, unknown>) =>
    saveQueue.patch(key, fields);
  const connected = relations.filter(
    (relation) =>
      relation.source_id === entityId || relation.target_id === entityId,
  );
  const tabs = [
    { id: "general", label: "Fiche", icon: FileText },
    { id: "checklists", label: "Checklists", icon: ListChecks },
    { id: "documents", label: "Documents", icon: Paperclip },
    { id: "comments", label: "Commentaires", icon: MessageSquare },
    { id: "relations", label: "Relations", icon: Link2 },
    { id: "core", label: "Core", icon: Link2 },
    { id: "history", label: "Journal", icon: History },
  ];
  return (
    <aside
      className="entity-panel"
      role="dialog"
      aria-label="Détail de la fiche"
    >
      <header className="entity-panel-header">
        <div className="panel-identity">
          {current && <EntityIcon type={current.type} size={21} />}
          <div>
            <span className="eyebrow">FICHE D’ENQUÊTE</span>
            <h2>
              {current?.title ||
                entities.find((entity) => entity.id === entityId)?.title ||
                "Chargement"}
            </h2>
          </div>
        </div>
        <button
          className="icon-button"
          onClick={onClose}
          aria-label="Fermer la fiche"
        >
          <X size={20} />
        </button>
      </header>
      {error ? (
        <div className="notice warning">{error}</div>
      ) : loading || !current ? (
        <Spinner />
      ) : (
        <>
          <div className="panel-save">
            <SaveFeedback resourceKey={key} />
          </div>
          <nav className="entity-tabs" aria-label="Sections de la fiche">
            {tabs.map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  className={tab === item.id ? "selected" : ""}
                  onClick={() => setTab(item.id)}
                >
                  <Icon size={14} />
                  {item.label}
                </button>
              );
            })}
          </nav>
          <div className="entity-panel-body">
            {tab === "core" && <CoreSuggestions caseId={caseId} entityId={entityId} onChanged={onChanged} />}
            {tab === "general" && (
              <div className="entity-general">
                <Field label="Titre">
                  <input
                    value={current.title}
                    maxLength={240}
                    onChange={(event) => patch({ title: event.target.value })}
                  />
                </Field>
                <div className="field-grid">
                  <Field label="Type d’entité">
                    <select
                      value={current.type}
                      onChange={(event) => patch({ type: event.target.value })}
                    >
                      {Object.entries(entityLabels).map(([value, label]) => (
                        <option value={value} key={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label="Statut">
                    <input
                      list="entity-statuses"
                      value={current.status}
                      maxLength={100}
                      onChange={(event) =>
                        patch({ status: event.target.value })
                      }
                    />
                    <datalist id="entity-statuses">
                      <option>À vérifier</option>
                      <option>En cours</option>
                      <option>Vérifié</option>
                      <option>À recouper</option>
                    </datalist>
                  </Field>
                </div>
                <Field label="Résumé de la fiche">
                  <textarea
                    value={current.summary}
                    maxLength={1500}
                    rows={3}
                    placeholder="Les informations essentielles qui apparaîtront sur le tableau"
                    onChange={(event) => patch({ summary: event.target.value })}
                  />
                </Field>
                <div className="field-grid">
                  <Field label="Priorité">
                    <select
                      value={current.priority}
                      onChange={(event) =>
                        patch({ priority: event.target.value })
                      }
                    >
                      {Object.entries(priorityLabels).map(([value, label]) => (
                        <option value={value} key={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label="Confiance (%)">
                    <input
                      type="number"
                      min={0}
                      max={100}
                      placeholder="Non évaluée"
                      value={current.confidence ?? ""}
                      onChange={(event) =>
                        patch({
                          confidence:
                            event.target.value === ""
                              ? null
                              : Number(event.target.value),
                        })
                      }
                    />
                  </Field>
                </div>
                <div className="field">
                  <span>Étiquettes</span>
                  <TagsEditor
                    value={current.tags}
                    onChange={(tags) => patch({ tags })}
                  />
                </div>
                <Field label="Description complète">
                  <textarea
                    rows={7}
                    value={current.description}
                    maxLength={100000}
                    onChange={(event) =>
                      patch({ description: event.target.value })
                    }
                  />
                </Field>
                <section className="detail-section">
                  <div className="section-title">
                    <h3>Propriétés</h3>
                    <button
                      className="text-button"
                      onClick={() =>
                        patch({
                          properties: [
                            ...current.properties,
                            { id: uuid(), label: "Nouveau champ", value: "" },
                          ],
                        })
                      }
                    >
                      <Plus size={14} />
                      Ajouter
                    </button>
                  </div>
                  {current.properties.map((property) => (
                    <div className="property-row" key={property.id}>
                      <input
                        aria-label="Nom du champ"
                        value={property.label}
                        maxLength={120}
                        onChange={(event) =>
                          patch({
                            properties: current.properties.map((item) =>
                              item.id === property.id
                                ? { ...item, label: event.target.value }
                                : item,
                            ),
                          })
                        }
                      />
                      <input
                        aria-label={property.label}
                        value={property.value}
                        maxLength={10000}
                        onChange={(event) =>
                          patch({
                            properties: current.properties.map((item) =>
                              item.id === property.id
                                ? { ...item, value: event.target.value }
                                : item,
                            ),
                          })
                        }
                      />
                      <button
                        className="icon-button"
                        title="Retirer le champ"
                        onClick={() =>
                          patch({
                            properties: current.properties.filter(
                              (item) => item.id !== property.id,
                            ),
                          })
                        }
                      >
                        <X size={14} />
                      </button>
                    </div>
                  ))}
                </section>
                <section className="detail-section">
                  <div className="section-title">
                    <h3>Dates importantes</h3>
                    <button
                      className="text-button"
                      onClick={() =>
                        patch({
                          dates: [
                            ...current.dates,
                            { id: uuid(), label: "Date", value: "" },
                          ],
                        })
                      }
                    >
                      <Plus size={14} />
                      Ajouter
                    </button>
                  </div>
                  {current.dates.map((date) => (
                    <div className="property-row" key={date.id}>
                      <input
                        aria-label="Intitulé de la date"
                        value={date.label}
                        maxLength={120}
                        onChange={(event) =>
                          patch({
                            dates: current.dates.map((item) =>
                              item.id === date.id
                                ? { ...item, label: event.target.value }
                                : item,
                            ),
                          })
                        }
                      />
                      <input
                        aria-label={date.label}
                        value={date.value}
                        placeholder="Date ou période"
                        maxLength={200}
                        onChange={(event) =>
                          patch({
                            dates: current.dates.map((item) =>
                              item.id === date.id
                                ? { ...item, value: event.target.value }
                                : item,
                            ),
                          })
                        }
                      />
                      <button
                        className="icon-button"
                        title="Retirer la date"
                        onClick={() =>
                          patch({
                            dates: current.dates.filter(
                              (item) => item.id !== date.id,
                            ),
                          })
                        }
                      >
                        <X size={14} />
                      </button>
                    </div>
                  ))}
                </section>
                <Field label="Notes d’investigation">
                  <textarea
                    rows={5}
                    value={current.notes}
                    maxLength={100000}
                    onChange={(event) => patch({ notes: event.target.value })}
                  />
                </Field>
                <section className="detail-section">
                  <h3>Provenance</h3>
                  <SourcesEditor
                    value={current.provenance}
                    documents={documents}
                    onChange={(provenance) => patch({ provenance })}
                  />
                </section>
                <div className="record-dates">
                  <span>Créée le {displayDate(current.created_at)}</span>
                  <span>Version {current.version}</span>
                </div>
                {!confirmDelete ? (
                  <button
                    className="text-button danger-text"
                    onClick={() => setConfirmDelete(true)}
                  >
                    <Trash2 size={14} />
                    Déplacer la fiche dans la corbeille
                  </button>
                ) : (
                  <div className="confirm-inline">
                    <p>
                      La fiche sera retirée des tableaux et restera récupérable
                      dans la corbeille.
                    </p>
                    <div className="button-row">
                      <button onClick={() => setConfirmDelete(false)}>
                        Annuler
                      </button>
                      <button
                        className="danger"
                        onClick={async () => {
                          try {
                            await saveQueue.flush(key);
                            const latest = saveQueue.draft<EntityDetail>(key)!;
                            if (saveQueue.entry(key)?.error)
                              throw new Error(
                                "Terminez l’enregistrement avant de déplacer la fiche.",
                              );
                            await mutation("/entities/" + entityId + "/trash", {
                              mutation_id: uuid(),
                              expected_version: latest.version,
                            });
                            onDeleted(entityId);
                          } catch (failure) {
                            toast(
                              failure instanceof Error
                                ? failure.message
                                : "Suppression impossible",
                            );
                          }
                        }}
                      >
                        Déplacer dans la corbeille
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}
            {tab === "checklists" && (
              <ChecklistEditor
                value={current.checklists}
                onChange={(checklists) => patch({ checklists })}
              />
            )}
            {tab === "documents" && (
              <DocumentList
                caseId={caseId}
                entityId={entityId}
                documents={documents}
                entities={entities}
                onChanged={onChanged}
                onOpenEntity={(id) => onOpen(id)}
                uploadLimit={uploadLimit}
              />
            )}
            {tab === "comments" && (
              <Comments
                key={entityId}
                entityId={entityId}
                entities={entities}
                onOpenEntity={(id) => onOpen(id)}
                onChange={onChanged}
              />
            )}
            {tab === "relations" && (
              <section>
                <div className="section-title">
                  <h3>Relations de cette fiche</h3>
                  <button
                    className="text-button"
                    onClick={() => onNewRelation(entityId)}
                  >
                    <Plus size={14} />
                    Relier
                  </button>
                </div>
                {connected.length ? (
                  connected.map((relation) => {
                    const otherId =
                      relation.source_id === entityId
                        ? relation.target_id
                        : relation.source_id;
                    const target = entities.find(
                      (entity) => entity.id === otherId,
                    );
                    return (
                      <div className="relation-row" key={relation.id}>
                        <div className="relation-row-main">
                          <span
                            className={
                              "relation-state state-" + relation.status
                            }
                          >
                            {relationStatusLabels[relation.status]}
                          </span>
                          <button
                            className="relation-entity"
                            onClick={() => onOpen(otherId)}
                          >
                            {target && (
                              <EntityIcon type={target.type} size={15} />
                            )}
                            {target?.title || "Fiche"}
                            <ChevronRight size={14} />
                          </button>
                          <button
                            className="text-button"
                            onClick={() => onRelation(relation)}
                          >
                            {relation.directed
                              ? relation.source_id === entityId
                                ? "→ "
                                : "← "
                              : "↔ "}
                            {relation.type}
                          </button>
                          {relation.description && (
                            <p>{relation.description}</p>
                          )}
                          <small>
                            {relation.confidence === null
                              ? "Confiance non évaluée"
                              : relation.confidence + " % de confiance"}{" "}
                            · {relation.sources.length} source
                            {relation.sources.length > 1 ? "s" : ""}
                          </small>
                        </div>
                        <button
                          className="icon-button"
                          onClick={() => onRelation(relation)}
                          aria-label="Modifier la relation"
                        >
                          <Link2 size={16} />
                        </button>
                      </div>
                    );
                  })
                ) : (
                  <Empty>Aucune relation enregistrée pour cette fiche.</Empty>
                )}
              </section>
            )}
            {tab === "history" && (
              <ActivityList
                caseId={caseId}
                entityId={entityId}
                version={current.version}
              />
            )}
          </div>
        </>
      )}
    </aside>
  );
}
function ChecklistEditor({
  value,
  onChange,
}: {
  value: Checklist[];
  onChange: (lists: Checklist[]) => void;
}) {
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const update = (id: string, fields: Partial<Checklist>) =>
    onChange(
      value.map((list) => (list.id === id ? { ...list, ...fields } : list)),
    );
  const reorder = (list: Checklist, index: number, direction: number) => {
    const items = [...list.items],
      target = index + direction;
    if (target < 0 || target >= items.length) return;
    [items[index], items[target]] = [items[target], items[index]];
    update(list.id, { items });
  };
  return (
    <div className="checklists">
      <button
        className="text-button"
        onClick={() =>
          onChange([
            ...value,
            { id: uuid(), title: "Nouvelle checklist", items: [] },
          ])
        }
      >
        <Plus size={14} />
        Créer une checklist
      </button>
      {value.length ? (
        value.map((list) => {
          const complete = list.items.filter((item) => item.done).length;
          return (
            <section className="checklist" key={list.id}>
              <div className="checklist-heading">
                <ListChecks size={17} />
                <input
                  aria-label="Titre de la checklist"
                  value={list.title}
                  maxLength={240}
                  onChange={(event) =>
                    update(list.id, { title: event.target.value })
                  }
                />
                <button
                  className="icon-button"
                  title="Retirer la checklist"
                  onClick={() =>
                    onChange(value.filter((item) => item.id !== list.id))
                  }
                >
                  <Trash2 size={14} />
                </button>
              </div>
              <div className="checklist-progress">
                <progress value={complete} max={list.items.length || 1} />
                <span>
                  {complete}/{list.items.length}
                </span>
              </div>
              {list.items.map((task, index) => (
                <div
                  className={"task " + (task.done ? "completed" : "")}
                  key={task.id}
                >
                  <input
                    type="checkbox"
                    aria-label={"Terminer " + task.text}
                    checked={task.done}
                    onChange={(event) =>
                      update(list.id, {
                        items: list.items.map((item) =>
                          item.id === task.id
                            ? { ...item, done: event.target.checked }
                            : item,
                        ),
                      })
                    }
                  />
                  <div className="task-main">
                    <input
                      aria-label="Texte de la tâche"
                      value={task.text}
                      maxLength={2000}
                      onChange={(event) =>
                        update(list.id, {
                          items: list.items.map((item) =>
                            item.id === task.id
                              ? { ...item, text: event.target.value }
                              : item,
                          ),
                        })
                      }
                    />
                    <input
                      className="task-due"
                      aria-label="Échéance de la tâche"
                      type="date"
                      value={task.due || ""}
                      onChange={(event) =>
                        update(list.id, {
                          items: list.items.map((item) =>
                            item.id === task.id
                              ? { ...item, due: event.target.value || null }
                              : item,
                          ),
                        })
                      }
                    />
                  </div>
                  <div className="task-tools">
                    <button
                      className="icon-button"
                      aria-label="Monter la tâche"
                      disabled={index === 0}
                      onClick={() => reorder(list, index, -1)}
                    >
                      <ArrowUp size={13} />
                    </button>
                    <button
                      className="icon-button"
                      aria-label="Descendre la tâche"
                      disabled={index === list.items.length - 1}
                      onClick={() => reorder(list, index, 1)}
                    >
                      <ArrowDown size={13} />
                    </button>
                    <button
                      className="icon-button"
                      aria-label="Retirer la tâche"
                      onClick={() =>
                        update(list.id, {
                          items: list.items.filter(
                            (item) => item.id !== task.id,
                          ),
                        })
                      }
                    >
                      <X size={13} />
                    </button>
                  </div>
                </div>
              ))}
              <form
                className="add-task"
                onSubmit={(event) => {
                  event.preventDefault();
                  const text = (drafts[list.id] || "").trim();
                  if (text) {
                    update(list.id, {
                      items: [
                        ...list.items,
                        { id: uuid(), text, done: false, due: null },
                      ],
                    });
                    setDrafts((current) => ({ ...current, [list.id]: "" }));
                  }
                }}
              >
                <input
                  placeholder="Ajouter une tâche"
                  aria-label={"Nouvelle tâche dans " + list.title}
                  value={drafts[list.id] || ""}
                  maxLength={2000}
                  onChange={(event) =>
                    setDrafts((current) => ({
                      ...current,
                      [list.id]: event.target.value,
                    }))
                  }
                />
                <button
                  type="submit"
                  className="icon-button"
                  aria-label="Ajouter la tâche"
                >
                  <Plus size={16} />
                </button>
              </form>
            </section>
          );
        })
      ) : (
        <Empty>
          Créez une checklist pour organiser les vérifications de cette fiche.
        </Empty>
      )}
    </div>
  );
}
const actionLabels: Record<string, string> = {
  "entity.created": "a créé la fiche",
  "entity.updated": "a modifié la fiche",
  "entity.deleted": "a déplacé la fiche dans la corbeille",
  "entity.restored": "a restauré la fiche",
  "comment.created": "a ajouté un commentaire",
  "document.uploaded": "a importé un document",
  "document.linked": "a ajouté un lien",
  "document.updated": "a modifié un document",
  "document.deleted": "a retiré un document",
  "document.restored": "a restauré un document",
  "relation.created": "a créé une relation",
  "relation.updated": "a modifié une relation",
  "relation.deleted": "a retiré une relation",
};
export function ActivityList({
  caseId,
  entityId,
  version,
}: {
  caseId: string;
  entityId?: string;
  version?: number;
}) {
  const [rows, setRows] = useState<Activity[] | null>(null),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api<Activity[]>(
      "/cases/" +
        caseId +
        "/activity" +
        (entityId ? "?entity_id=" + entityId : ""),
    )
      .then((value) => {
        if (active) setRows(value);
      })
      .catch(() => {
        if (active) setError("Journal indisponible");
      });
    return () => {
      active = false;
    };
  }, [caseId, entityId, version]);
  if (error) return <p className="inline-error">{error}</p>;
  if (!rows) return <Spinner />;
  return (
    <div className="activity-list">
      {rows.map((row) => (
        <article className="activity-row" key={row.id}>
          <History size={14} />
          <div>
            <p>
              <strong>{row.author}</strong>{" "}
              {actionLabels[row.action] || row.action}
            </p>
            {Array.isArray(row.detail.fields) && (
              <small>
                Champs · {(row.detail.fields as string[]).join(", ")}
              </small>
            )}
            <time>{displayDate(row.created_at)}</time>
          </div>
        </article>
      ))}
    </div>
  );
}
