import { useEffect, useState } from "react";
import { mutation, useMutationId } from "./api";
import { saveQueue, useSaveEntry } from "./saveQueue";
import { Field, Modal, SaveFeedback, useToast } from "./ui";
import { SourcesEditor } from "./SourcesEditor";
import {
  relationStatusLabels,
  uuid,
  type DocumentRecord,
  type EntitySummary,
  type Relation,
} from "./types";

export function RelationEditor({
  caseId,
  relation,
  source,
  target,
  entities,
  documents,
  onClose,
  onChanged,
}: {
  caseId: string;
  relation?: Relation;
  source?: string;
  target?: string;
  entities: EntitySummary[];
  documents: DocumentRecord[];
  onClose: () => void;
  onChanged: () => void;
}) {
  const key = relation ? "relation:" + relation.id : undefined;
  useSaveEntry(key);
  const [draft, setDraft] = useState({
    source_id: source || entities[0]?.id || "",
    target_id: target || entities[1]?.id || "",
    type: "Est lié à",
    description: "",
    confidence: null,
    status: "hypothesis",
    directed: true,
    sources: [],
    valid_from: null,
    valid_to: null,
  } as Omit<
    Relation,
    | "id"
    | "investigation_id"
    | "version"
    | "deleted_at"
    | "created_at"
    | "updated_at"
  >);
  const [busy, setBusy] = useState(false),
    [confirm, setConfirm] = useState(false);
  const toast = useToast(),
    requestId = useMutationId();
  useEffect(() => {
    if (relation) saveQueue.seed("relation", relation, caseId);
  }, [relation, caseId]);
  const current = (key ? saveQueue.draft<Relation>(key) : draft) || draft;
  const patch = (changes: Record<string, unknown>) => {
    if (key) saveQueue.patch(key, changes);
    else setDraft((value) => ({ ...value, ...changes }));
  };
  return (
    <Modal
      title={relation ? "Relation" : "Créer une relation"}
      onClose={onClose}
      wide
    >
      <div className="form-stack">
        {key && <SaveFeedback resourceKey={key} />}
        <div className="field-grid">
          <Field label="Entité source">
            <select
              value={current.source_id}
              onChange={(event) => patch({ source_id: event.target.value })}
            >
              {entities.map((entity) => (
                <option key={entity.id} value={entity.id}>
                  {entity.title}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Entité cible">
            <select
              value={current.target_id}
              onChange={(event) => patch({ target_id: event.target.value })}
            >
              {entities.map((entity) => (
                <option key={entity.id} value={entity.id}>
                  {entity.title}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <Field label="Type de relation">
          <input
            value={current.type}
            maxLength={160}
            onChange={(event) => patch({ type: event.target.value })}
            list="relation-types"
          />
          <datalist id="relation-types">
            <option>Travaille pour</option>
            <option>Localisé à</option>
            <option>Documente</option>
            <option>Utilise</option>
            <option>Est lié à</option>
          </datalist>
        </Field>
        <label className="check-label">
          <input
            type="checkbox"
            checked={current.directed}
            onChange={(event) => patch({ directed: event.target.checked })}
          />
          Relation directionnelle
        </label>
        <div className="field-grid">
          <Field label="Vérification">
            <select
              value={current.status}
              onChange={(event) => patch({ status: event.target.value })}
            >
              {Object.entries(relationStatusLabels).map(([value, label]) => (
                <option key={value} value={value}>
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
        <Field label="Description">
          <textarea
            rows={4}
            value={current.description}
            onChange={(event) => patch({ description: event.target.value })}
          />
        </Field>
        <div className="field-grid">
          <Field label="Valide depuis">
            <input
              value={current.valid_from || ""}
              placeholder="Date ou période"
              onChange={(event) =>
                patch({ valid_from: event.target.value || null })
              }
            />
          </Field>
          <Field label="Valide jusqu’au">
            <input
              value={current.valid_to || ""}
              onChange={(event) =>
                patch({ valid_to: event.target.value || null })
              }
            />
          </Field>
        </div>
        <SourcesEditor
          value={current.sources}
          documents={documents}
          onChange={(sources) => patch({ sources })}
        />
        {!relation ? (
          <button
            className="primary"
            disabled={
              busy ||
              !current.type.trim() ||
              !current.source_id ||
              !current.target_id
            }
            onClick={async () => {
              setBusy(true);
              try {
                await mutation("/cases/" + caseId + "/relations", {
                  ...current,
                  mutation_id: requestId(current),
                });
                onChanged();
                onClose();
              } catch (error) {
                toast((error as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            Créer la relation
          </button>
        ) : (
          <div className="danger-zone">
            {confirm ? (
              <>
                <p>Retirer cette relation du dossier ?</p>
                <button
                  className="danger"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      await saveQueue.flush(key!);
                      const entry = saveQueue.entry(key!);
                      if (entry?.error || entry?.conflict)
                        throw new Error(
                          "Résoudre la sauvegarde avant de continuer",
                        );
                      await mutation("/relations/" + relation.id + "/trash", {
                        mutation_id: uuid(),
                        expected_version: entry!.version,
                      });
                      onChanged();
                      onClose();
                    } catch (error) {
                      toast((error as Error).message);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  Confirmer la suppression
                </button>
              </>
            ) : (
              <button
                className="text-button danger-text"
                onClick={() => setConfirm(true)}
              >
                Supprimer la relation
              </button>
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}
