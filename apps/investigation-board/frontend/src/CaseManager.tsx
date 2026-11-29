import { useEffect, useRef, useState } from "react";
import {
  Archive,
  FolderOpen,
  Plus,
  Search,
  Upload,
  RotateCcw,
  Download,
  DatabaseBackup,
} from "lucide-react";
import { api, mutation, useMutationId } from "./api";
import { saveQueue, useSaveEntry } from "./saveQueue";
import { Empty, Field, Modal, SaveFeedback, TagsEditor, useToast } from "./ui";
import { displayDate, formatBytes, uuid, type Investigation } from "./types";
export function CaseManager({
  onOpen,
  onClose,
}: {
  onOpen: (item: Investigation) => void;
  onClose?: () => void;
}) {
  const [cases, setCases] = useState<Investigation[]>([]),
    [mode, setMode] = useState("active"),
    [query, setQuery] = useState(""),
    [title, setTitle] = useState(""),
    [creating, setCreating] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importPassword, setImportPassword] = useState("");
  const requestId = useMutationId();
  const toast = useToast(),
    input = useRef<HTMLInputElement>(null);
  const load = () =>
    api<Investigation[]>("/cases?mode=" + mode)
      .then(setCases)
      .catch((error) => setError(error.message));
  useEffect(() => {
    void load();
  }, [mode]);
  const contents = (
    <div className="case-manager">
      <div className="manager-toolbar">
        <div className="search-input">
          <Search size={16} />
          <input
            placeholder="Rechercher une enquête"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>
        <button className="primary" onClick={() => setCreating(true)}>
          <Plus size={16} />
          Nouvelle enquête
        </button>
        <button disabled={busy} onClick={() => input.current?.click()}>
          <Upload size={15} />
          Importer un dossier
        </button>
        <input
          ref={input}
          type="file"
          accept=".oib,.zip"
          hidden
          onChange={(event) => {
            setImportFile(event.target.files?.[0] || null);
            setImportPassword("");
            event.target.value = "";
          }}
        />
      </div>
      {importFile && (
        <Modal
          title="Importer un dossier"
          onClose={() => {
            if (!busy) setImportFile(null);
          }}
        >
          <form
            className="form-stack"
            onSubmit={async (event) => {
              event.preventDefault();
              setBusy(true);
              setError("");
              try {
                const data = new FormData();
                data.append("file", importFile);
                if (importPassword) data.append("password", importPassword);
                const item = await api<Investigation>("/imports/archive", {
                  method: "POST",
                  body: data,
                });
                setImportFile(null);
                setImportPassword("");
                onOpen(item);
                toast("Dossier importé");
              } catch (failure) {
                setError((failure as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            <p>{importFile.name}</p>
            <Field
              label="Mot de passe de l’archive"
              hint="Facultatif pour une archive provenant de ce coffre."
            >
              <input
                type="password"
                autoComplete="off"
                value={importPassword}
                onChange={(event) => setImportPassword(event.target.value)}
              />
            </Field>
            {error && <p className="inline-error">{error}</p>}
            <button className="primary" disabled={busy}>
              {busy ? "Import…" : "Importer"}
            </button>
          </form>
        </Modal>
      )}
      <div className="segmented">
        {[
          ["active", "En cours"],
          ["archived", "Archives"],
          ["trash", "Corbeille"],
        ].map(([value, label]) => (
          <button
            className={mode === value ? "selected" : ""}
            onClick={() => setMode(value)}
            key={value}
          >
            {label}
          </button>
        ))}
      </div>
      {error && <p className="inline-error">{error}</p>}
      {busy && <p>Import et vérification des pièces jointes en cours…</p>}
      {creating && (
        <form
          className="new-case-form"
          onSubmit={async (event) => {
            event.preventDefault();
            setBusy(true);
            try {
              const item = await mutation<Investigation>("/cases", {
                title,
                mutation_id: requestId({ title }),
              });
              onOpen(item);
            } catch (error) {
              setError((error as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <Field label="Titre de l’enquête">
            <input
              autoFocus
              required
              maxLength={240}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </Field>
          <button className="primary" disabled={busy || !title.trim()}>
            Créer
          </button>
          <button type="button" onClick={() => setCreating(false)}>
            Annuler
          </button>
        </form>
      )}
      <div className="case-grid">
        {cases
          .filter((item) =>
            (
              item.title +
              " " +
              item.description +
              " " +
              item.category +
              " " +
              item.tags.join(" ")
            )
              .toLocaleLowerCase()
              .includes(query.toLocaleLowerCase()),
          )
          .map((item) => (
            <article className="case-card" key={item.id}>
              <div className="case-card-top">
                <FolderOpen size={23} />
                <small>{item.category || "Enquête"}</small>
              </div>
              <h3>{item.title}</h3>
              <p>{item.description || "Aucune description"}</p>
              <div className="tags">
                {item.tags.map((tag) => (
                  <span className="tag" key={tag}>
                    {tag}
                  </span>
                ))}
              </div>
              <footer>
                <span>
                  {item.entity_count} fiches · {item.board_count} vues
                </span>
                {item.deleted_at ? (
                  <button
                    onClick={async () => {
                      try {
                        await mutation("/cases/" + item.id + "/restore", {
                          mutation_id: uuid(),
                          expected_version: item.version,
                        });
                        await load();
                      } catch (error) {
                        toast((error as Error).message);
                      }
                    }}
                  >
                    <RotateCcw size={14} />
                    Restaurer
                  </button>
                ) : (
                  <button onClick={() => onOpen(item)}>Ouvrir →</button>
                )}
              </footer>
              <time>{displayDate(item.updated_at)}</time>
            </article>
          ))}
      </div>
      {!cases.length && (
        <Empty>
          {mode === "trash"
            ? "La corbeille est vide."
            : "Créez ou importez une enquête pour commencer."}
        </Empty>
      )}
    </div>
  );
  return onClose ? (
    <Modal title="Enquêtes" wide onClose={onClose}>
      {contents}
    </Modal>
  ) : (
    <main className="case-home">
      <header>
        <FolderOpen size={28} />
        <div>
          <span className="eyebrow">OSINT INVESTIGATION BOARD</span>
          <h1>Vos enquêtes</h1>
        </div>
      </header>
      {contents}
    </main>
  );
}
export function CaseSettings({
  item,
  onClose,
  onChanged,
  onDeleted,
}: {
  item: Investigation;
  onClose: () => void;
  onChanged: () => void;
  onDeleted: () => void;
}) {
  const key = "case:" + item.id;
  useSaveEntry(key);
  useEffect(() => {
    saveQueue.seed("case", item, item.id);
  }, [item]);
  const current = saveQueue.draft<Investigation>(key) || item;
  const [confirmation, setConfirmation] = useState(""),
    [deleting, setDeleting] = useState(false);
  const toast = useToast();
  return (
    <Modal title="Paramètres de l’enquête" onClose={onClose}>
      <div className="form-stack">
        <SaveFeedback resourceKey={key} />
        <Field label="Titre">
          <input
            value={current.title}
            maxLength={240}
            onChange={(event) =>
              saveQueue.patch(key, { title: event.target.value })
            }
          />
        </Field>
        <Field label="Description">
          <textarea
            value={current.description}
            rows={4}
            onChange={(event) =>
              saveQueue.patch(key, { description: event.target.value })
            }
          />
        </Field>
        <Field label="Catégorie">
          <input
            value={current.category}
            onChange={(event) =>
              saveQueue.patch(key, { category: event.target.value })
            }
          />
        </Field>
        <div className="field">
          <span>Étiquettes</span>
          <TagsEditor
            value={current.tags}
            onChange={(tags) => saveQueue.patch(key, { tags })}
          />
        </div>
        <button
          onClick={() => saveQueue.patch(key, { archived: !current.archived })}
        >
          <Archive size={15} />
          {current.archived ? "Reprendre l’enquête" : "Archiver l’enquête"}
        </button>
        <button
          onClick={async () => {
            await saveQueue.flushAll();
            if (saveQueue.pendingCount()) {
              toast("Terminer les sauvegardes avant l’export");
              return;
            }
            window.location.assign("/api/v1/cases/" + item.id + "/export");
          }}
        >
          <Download size={15} />
          Exporter le dossier et ses pièces jointes
        </button>
        <div className="danger-zone">
          <h3>Corbeille</h3>
          <p>
            Le dossier et ses éléments restent récupérables depuis le
            gestionnaire des enquêtes. Saisissez son titre pour confirmer.
          </p>
          <input
            aria-label="Confirmer le titre de l’enquête"
            value={confirmation}
            onChange={(event) => setConfirmation(event.target.value)}
            placeholder={current.title}
          />
          <button
            className="danger"
            disabled={deleting || confirmation !== current.title}
            onClick={async () => {
              setDeleting(true);
              try {
                await saveQueue.flushAll();
                if (saveQueue.pendingCount())
                  throw new Error(
                    "Terminer les sauvegardes avant la suppression",
                  );
                await mutation("/cases/" + item.id + "/trash", {
                  mutation_id: uuid(),
                  expected_version: saveQueue.entry(key)!.version,
                  confirmation,
                });
                onChanged();
                onDeleted();
              } catch (error) {
                toast((error as Error).message);
              } finally {
                setDeleting(false);
              }
            }}
          >
            Déplacer l’enquête dans la corbeille
          </button>
        </div>
      </div>
    </Modal>
  );
}
interface Backup {
  id: string;
  status: string;
  size?: number;
  created_at: string;
  error?: string;
}
export function Backups({ onClose }: { onClose: () => void }) {
  const [rows, setRows] = useState<Backup[]>([]),
    [error, setError] = useState("");
  const load = () =>
    api<Backup[]>("/backups")
      .then(setRows)
      .catch((error) => setError(error.message));
  useEffect(() => {
    void load();
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, []);
  return (
    <Modal title="Sauvegardes locales" onClose={onClose}>
      <div className="form-stack">
        <p>
          Une sauvegarde regroupe toutes les enquêtes, la base et les originaux.
          Les sept dernières sauvegardes valides sont conservées.
        </p>
        <button
          className="primary"
          disabled={rows.some((row) => row.status === "running")}
          onClick={async () => {
            try {
              await saveQueue.flushAll();
              if (saveQueue.pendingCount())
                throw new Error("Terminer les sauvegardes avant de continuer");
              await mutation("/backups", { mutation_id: uuid() });
              await load();
            } catch (error) {
              setError((error as Error).message);
            }
          }}
        >
          <DatabaseBackup size={16} />
          Créer une sauvegarde
        </button>
        {error && <p className="inline-error">{error}</p>}
        {rows.map((row) => (
          <article className="backup-row" key={row.id}>
            <div>
              <strong>{displayDate(row.created_at)}</strong>
              <small>
                {row.status === "ready"
                  ? formatBytes(row.size || 0)
                  : row.status === "running"
                    ? "En cours…"
                    : row.error || row.status}
              </small>
            </div>
            {row.status === "ready" && (
              <a
                className="button"
                href={"/api/v1/backups/" + row.id + "/download"}
                download
              >
                <Download size={15} />
                Télécharger
              </a>
            )}
          </article>
        ))}
        <p className="muted">
          Pour réimporter un dossier, utilisez son export chiffré .oib dans le
          gestionnaire des enquêtes. La restauration complète s’effectue service
          arrêté, avec la procédure installée dans la documentation.
        </p>
      </div>
    </Modal>
  );
}
