import { useMemo, useState } from "react";
import { mutation, useMutationId } from "./api";
import { EntityIcon, Field, Modal, useToast } from "./ui";
import {
  entityLabels,
  uuid,
  type EntityDetail,
  type EntityType,
} from "./types";
const templates: Record<EntityType, string[]> = {
  person: ["Nom complet", "Activité", "Nationalité"],
  organization: ["Raison sociale", "Identifiant légal", "Secteur"],
  place: ["Adresse", "Coordonnées", "Pays"],
  identity: ["Identifiant", "Plateforme", "URL du profil"],
  infrastructure: ["Domaine ou adresse", "Type", "Opérateur"],
  document: ["Référence", "Auteur", "Date de publication"],
  event: ["Date", "Lieu", "Participants"],
  note: [],
};
export function NewEntity({
  caseId,
  onClose,
  onCreated,
}: {
  caseId: string;
  onClose: () => void;
  onCreated: (entity: EntityDetail, place: boolean) => void;
}) {
  const [type, setType] = useState<EntityType>("person"),
    [title, setTitle] = useState(""),
    [summary, setSummary] = useState(""),
    [place, setPlace] = useState(true),
    [busy, setBusy] = useState(false);
  const toast = useToast();
  const requestId = useMutationId();
  const properties = useMemo(
    () => templates[type].map((label) => ({ id: uuid(), label, value: "" })),
    [type],
  );
  return (
    <Modal title="Nouvelle fiche" onClose={onClose}>
      <form
        className="form-stack"
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          try {
            const body = { type, title, summary, properties };
            const entity = await mutation<EntityDetail>(
              "/cases/" + caseId + "/entities",
              { ...body, mutation_id: requestId(body) },
            );
            onCreated(entity, place);
          } catch (error) {
            toast((error as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="entity-type-grid">
          {Object.entries(entityLabels).map(([value, label]) => (
            <button
              type="button"
              key={value}
              className={type === value ? "selected" : ""}
              onClick={() => setType(value as EntityType)}
            >
              <EntityIcon type={value as EntityType} size={19} />
              {label}
            </button>
          ))}
        </div>
        <Field label="Titre">
          <input
            autoFocus
            required
            maxLength={240}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
          />
        </Field>
        <Field label="Résumé">
          <textarea
            rows={3}
            maxLength={1500}
            value={summary}
            onChange={(event) => setSummary(event.target.value)}
          />
        </Field>
        <label className="check-label">
          <input
            type="checkbox"
            checked={place}
            onChange={(event) => setPlace(event.target.checked)}
          />
          Ajouter à la vue actuelle
        </label>
        <button className="primary" disabled={busy || !title.trim()}>
          {busy ? "Création…" : "Créer la fiche"}
        </button>
      </form>
    </Modal>
  );
}
