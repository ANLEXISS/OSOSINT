import { useEffect, useRef, useState } from "react";
import {
  Upload,
  Link2,
  FileText,
  Image,
  Download,
  ExternalLink,
  Trash2,
  ArrowLeft,
  ArrowRight,
  Copy,
} from "lucide-react";
import workerUrl from "pdfjs-dist/legacy/build/pdf.worker.mjs?url";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { api, csrfToken, mutation, ApiError, useMutationId } from "./api";
import { Comments } from "./Comments";
import {
  copyText,
  Empty,
  Field,
  Modal,
  SaveFeedback,
  Spinner,
  useToast,
} from "./ui";
import { saveQueue, useSaveEntry } from "./saveQueue";
import {
  displayDate,
  formatBytes,
  uuid,
  type DocumentRecord,
  type EntitySummary,
} from "./types";

const activeUploads = new Set<XMLHttpRequest>();
window.addEventListener("beforeunload", (event) => {
  if (activeUploads.size) {
    event.preventDefault();
    event.returnValue = "";
  }
});

function uploadOne(
  caseId: string,
  entityId: string | undefined,
  file: File,
  key: string,
  progress: (value: number) => void,
): Promise<DocumentRecord> {
  return new Promise((resolve, reject) => {
    const data = new FormData();
    data.append("file", file);
    data.append("upload_key", key);
    if (entityId) data.append("entity_id", entityId);
    const request = new XMLHttpRequest();
    request.open("POST", "/api/v1/cases/" + caseId + "/documents/upload");
    request.setRequestHeader("X-CSRF-Token", csrfToken());
    request.upload.onprogress = (event) => {
      if (event.lengthComputable)
        progress(Math.round((event.loaded / event.total) * 100));
    };
    activeUploads.add(request);
    request.onload = () => {
      activeUploads.delete(request);
      try {
        const value = JSON.parse(request.responseText);
        if (request.status >= 200 && request.status < 300) resolve(value);
        else
          reject(
            new ApiError(
              request.status,
              typeof value.detail === "string" ? value.detail : "Import refusé",
              value.detail,
            ),
          );
      } catch {
        reject(new Error("Réponse d’import illisible"));
      }
    };
    request.onerror = () => {
      activeUploads.delete(request);
      reject(new Error("Connexion interrompue pendant l’import"));
    };
    request.onabort = () => {
      activeUploads.delete(request);
      reject(new Error("Import interrompu"));
    };
    request.send(data);
  });
}
export function DocumentList({
  caseId,
  entityId,
  documents,
  entities,
  onChanged,
  onOpenEntity,
  uploadLimit,
}: {
  caseId: string;
  entityId?: string;
  documents: DocumentRecord[];
  entities: EntitySummary[];
  onChanged: () => void;
  onOpenEntity: (id: string) => void;
  uploadLimit: number;
}) {
  const [selected, setSelected] = useState<DocumentRecord | null>(null);
  const [link, setLink] = useState(false);
  const [attempts, setAttempts] = useState<
    {
      id: string;
      file: File;
      progress: number;
      error?: string;
      done?: boolean;
    }[]
  >([]);
  const [query, setQuery] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const toast = useToast();
  const run = async (attempt: { id: string; file: File }) => {
    setAttempts((current) =>
      current.map((item) =>
        item.id === attempt.id
          ? { ...item, error: undefined, progress: 0 }
          : item,
      ),
    );
    try {
      await uploadOne(caseId, entityId, attempt.file, attempt.id, (progress) =>
        setAttempts((current) =>
          current.map((item) =>
            item.id === attempt.id ? { ...item, progress } : item,
          ),
        ),
      );
      setAttempts((current) =>
        current.map((item) =>
          item.id === attempt.id
            ? { ...item, done: true, progress: 100 }
            : item,
        ),
      );
      onChanged();
    } catch (error) {
      setAttempts((current) =>
        current.map((item) =>
          item.id === attempt.id
            ? {
                ...item,
                error:
                  error instanceof Error ? error.message : "Import interrompu",
              }
            : item,
        ),
      );
    }
  };
  const addFiles = (files: FileList | File[]) => {
    const accepted = Array.from(files).filter((file) => {
      if (file.size > uploadLimit) {
        toast(file.name + " dépasse la limite de " + formatBytes(uploadLimit));
        return false;
      }
      return true;
    });
    const created = accepted.map((file) => ({ id: uuid(), file, progress: 0 }));
    setAttempts((current) => [
      ...current.filter((item) => !item.done),
      ...created,
    ]);
    void (async () => {
      for (const attempt of created) await run(attempt);
    })();
  };
  useEffect(() => {
    const pending = attempts.some((item) => !item.done && !item.error);
    if (!pending) return;
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [attempts]);
  const shown = documents.filter(
    (document) =>
      (!entityId || document.entity_id === entityId) &&
      document.filename.toLocaleLowerCase().includes(query.toLocaleLowerCase()),
  );
  return (
    <div className="document-section">
      <div className="document-toolbar">
        <input
          type="file"
          multiple
          hidden
          ref={input}
          onChange={(event) => {
            if (event.target.files) addFiles(event.target.files);
            event.target.value = "";
          }}
        />
        <button onClick={() => input.current?.click()}>
          <Upload size={15} />
          Importer des fichiers
        </button>
        <button onClick={() => setLink(true)}>
          <Link2 size={15} />
          Ajouter un lien
        </button>
      </div>
      <div
        className="file-drop-zone"
        onDragOver={(event) => {
          if (event.dataTransfer.types.includes("Files"))
            event.preventDefault();
        }}
        onDrop={(event) => {
          if (event.dataTransfer.files.length) {
            event.preventDefault();
            addFiles(event.dataTransfer.files);
          }
        }}
      >
        Déposez vos documents ici · {formatBytes(uploadLimit)} maximum par
        fichier
      </div>
      {attempts
        .filter((attempt) => !attempt.done)
        .map((attempt) => (
          <div className="upload-progress" key={attempt.id}>
            <span>{attempt.file.name}</span>
            <progress max={100} value={attempt.progress} />
            {attempt.error ? (
              <>
                <small className="inline-error">{attempt.error}</small>
                <button onClick={() => void run(attempt)}>Réessayer</button>
              </>
            ) : (
              <small>{attempt.progress} %</small>
            )}
          </div>
        ))}
      {!entityId && (
        <input
          className="document-search"
          placeholder="Rechercher un document"
          aria-label="Rechercher un document"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      )}
      <div className="document-list">
        {shown.length ? (
          shown.map((document) => (
            <button
              className="document-row"
              key={document.id}
              onClick={() => setSelected(document)}
            >
              <span className="file-icon">
                {document.kind === "link" ? (
                  <Link2 size={21} />
                ) : document.metadata.preview === "image" ? (
                  <Image size={21} />
                ) : (
                  <FileText size={21} />
                )}
              </span>
              <span className="document-row-main">
                <strong>{document.filename}</strong>
                <small>
                  {document.kind === "file"
                    ? formatBytes(document.size) + " · "
                    : ""}
                  {displayDate(document.created_at)}
                </small>
                {!entityId && document.entity_id && (
                  <small>
                    {entities.find((entity) => entity.id === document.entity_id)
                      ?.title || "Fiche associée"}
                  </small>
                )}
              </span>
              <span className="document-kind">
                {document.kind === "link"
                  ? "Lien"
                  : document.metadata.preview === "none"
                    ? "Fichier"
                    : "Aperçu"}
              </span>
            </button>
          ))
        ) : (
          <Empty>Aucun document dans cette sélection.</Empty>
        )}
      </div>
      {link && (
        <AddLink
          caseId={caseId}
          entityId={entityId}
          onClose={() => setLink(false)}
          onDone={() => {
            setLink(false);
            onChanged();
          }}
        />
      )}
      {selected && (
        <DocumentModal
          document={selected}
          entities={entities}
          onOpenEntity={onOpenEntity}
          onClose={() => setSelected(null)}
          onChanged={onChanged}
        />
      )}
    </div>
  );
}
function AddLink({
  caseId,
  entityId,
  onClose,
  onDone,
}: {
  caseId: string;
  entityId?: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const [title, setTitle] = useState(""),
    [url, setUrl] = useState(""),
    [caption, setCaption] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const requestId = useMutationId();
  return (
    <Modal title="Ajouter une source web" onClose={onClose}>
      <form
        className="form-stack"
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          setError("");
          try {
            await mutation("/cases/" + caseId + "/documents/link", {
              mutation_id: requestId({ entityId, title, url, caption }),
              entity_id: entityId || null,
              title,
              url,
              caption,
            });
            onDone();
          } catch (failure) {
            setError(
              failure instanceof Error
                ? failure.message
                : "Enregistrement impossible",
            );
          } finally {
            setBusy(false);
          }
        }}
      >
        <Field label="Titre">
          <input
            autoFocus
            required
            maxLength={240}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
          />
        </Field>
        <Field label="Adresse web">
          <input
            type="url"
            required
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            placeholder="https://…"
          />
        </Field>
        <Field label="Note de provenance">
          <textarea
            value={caption}
            maxLength={5000}
            onChange={(event) => setCaption(event.target.value)}
            rows={3}
          />
        </Field>
        {error && <p className="inline-error">{error}</p>}
        <div className="modal-actions">
          <button type="button" onClick={onClose}>
            Annuler
          </button>
          <button className="primary" disabled={busy}>
            Ajouter le lien
          </button>
        </div>
      </form>
    </Modal>
  );
}
function PdfPreview({ document }: { document: DocumentRecord }) {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null),
    [page, setPage] = useState(1),
    [error, setError] = useState("");
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    let active = true;
    let job: { destroy: () => Promise<void> } | undefined;
    void (async () => {
      try {
        const library = await import("pdfjs-dist/legacy/build/pdf.mjs");
        library.GlobalWorkerOptions.workerSrc = workerUrl;
        const response = await fetch(
          "/api/v1/documents/" + document.id + "/original",
          { credentials: "same-origin", cache: "no-store" },
        );
        if (!response.ok) throw new Error("Original PDF indisponible");
        const loading = library.getDocument({
          data: new Uint8Array(await response.arrayBuffer()),
          enableXfa: false,
          cMapUrl: location.origin + "/pdf-resources/cmaps/",
          cMapPacked: true,
          standardFontDataUrl:
            location.origin + "/pdf-resources/standard_fonts/",
          wasmUrl: location.origin + "/pdf-resources/wasm/",
        });
        job = loading;
        const loaded = await loading.promise;
        if (active) setPdf(loaded);
        else await loading.destroy();
      } catch (failure) {
        if (active)
          setError(
            failure instanceof Error
              ? failure.message
              : "Prévisualisation PDF indisponible",
          );
      }
    })();
    return () => {
      active = false;
      if (job) void job.destroy();
    };
  }, [document.id]);
  useEffect(() => {
    if (!pdf || !canvas.current) return;
    let active = true;
    let rendering: { cancel: () => void } | undefined;
    void (async () => {
      try {
        const selected = await pdf.getPage(page);
        if (!active || !canvas.current) return;
        const normal = selected.getViewport({ scale: 1 });
        const width = Math.min(
          1050,
          canvas.current.parentElement?.clientWidth || 700,
        );
        const viewport = selected.getViewport({ scale: width / normal.width });
        const target = canvas.current;
        target.width = Math.ceil(viewport.width);
        target.height = Math.ceil(viewport.height);
        const task = selected.render({
          canvasContext: target.getContext("2d")!,
          canvas: target,
          viewport,
        });
        rendering = task;
        await task.promise;
      } catch (failure) {
        if (
          active &&
          !(
            failure instanceof Error &&
            failure.name === "RenderingCancelledException"
          )
        )
          setError(
            "Cette page ne peut pas être affichée. L’original reste téléchargeable.",
          );
      }
    })();
    return () => {
      active = false;
      rendering?.cancel();
    };
  }, [pdf, page]);
  if (error) return <div className="notice warning">{error}</div>;
  return (
    <div className="pdf-preview">
      {pdf ? (
        <div className="pdf-toolbar">
          <button
            className="icon-button"
            aria-label="Page précédente"
            disabled={page <= 1}
            onClick={() => setPage((value) => value - 1)}
          >
            <ArrowLeft size={16} />
          </button>
          <span>
            Page {page} sur {pdf.numPages}
          </span>
          <button
            className="icon-button"
            aria-label="Page suivante"
            disabled={page >= pdf.numPages}
            onClick={() => setPage((value) => value + 1)}
          >
            <ArrowRight size={16} />
          </button>
        </div>
      ) : (
        <Spinner label="Préparation du PDF" />
      )}
      <canvas ref={canvas} aria-label="Page du document PDF" />
    </div>
  );
}
function TextPreview({ id }: { id: string }) {
  const [value, setValue] = useState<{
      text: string;
      truncated: boolean;
    } | null>(null),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api<{ text: string; truncated: boolean }>("/documents/" + id + "/preview")
      .then((result) => {
        if (active) setValue(result);
      })
      .catch(() => {
        if (active) setError("Aperçu indisponible");
      });
    return () => {
      active = false;
    };
  }, [id]);
  return value ? (
    <>
      {value.truncated && (
        <p className="muted">Aperçu limité aux premiers 256 Kio.</p>
      )}
      <pre className="text-preview">{value.text}</pre>
    </>
  ) : error ? (
    <p className="inline-error">{error}</p>
  ) : (
    <Spinner />
  );
}
export function DocumentModal({
  document,
  entities,
  onOpenEntity,
  onClose,
  onChanged,
}: {
  document: DocumentRecord;
  entities: EntitySummary[];
  onOpenEntity: (id: string) => void;
  onClose: () => void;
  onChanged: () => void;
}) {
  const key = "document:" + document.id;
  useSaveEntry(key);
  const toast = useToast();
  useEffect(() => {
    saveQueue.seed("document", document, document.investigation_id);
  }, [document]);
  const current = saveQueue.draft<DocumentRecord>(key) || document;
  const [remove, setRemove] = useState(false);
  return (
    <Modal title={current.filename} wide onClose={onClose}>
      <div className="document-detail">
        <div className="document-details-toolbar">
          {current.kind === "link" ? (
            <a
              className="button"
              href={current.url!}
              target="_blank"
              rel="noopener noreferrer"
            >
              <ExternalLink size={15} />
              Ouvrir le lien
            </a>
          ) : (
            <a
              className="button"
              href={"/api/v1/documents/" + current.id + "/original"}
              download
            >
              <Download size={15} />
              Télécharger l’original
            </a>
          )}
          <button
            className="icon-button danger-text"
            aria-label="Retirer le document"
            onClick={() => setRemove(true)}
          >
            <Trash2 size={16} />
          </button>
        </div>
        {current.kind === "file" && (
          <div className="preview-container">
            {current.metadata.preview === "image" ? (
              <img
                className="image-preview"
                src={"/api/v1/documents/" + current.id + "/preview"}
                alt={current.filename}
              />
            ) : current.metadata.preview === "pdf" ? (
              <PdfPreview document={current} />
            ) : current.metadata.preview === "text" ? (
              <TextPreview id={current.id} />
            ) : (
              <Empty>
                {current.metadata.preview_reason ||
                  "L’original est disponible au téléchargement."}
              </Empty>
            )}
          </div>
        )}
        <div className="document-metadata">
          <span>
            {current.kind === "file"
              ? formatBytes(current.size) + " · " + current.media_type
              : "Lien web enregistré"}
          </span>
          <span>{displayDate(current.created_at)}</span>
          {current.sha256 && (
            <div className="hash-line">
              <label>SHA-256</label>
              <code>{current.sha256}</code>
              <button
                className="icon-button"
                title="Copier l’empreinte"
                onClick={() =>
                  void copyText(current.sha256!)
                    .then(() => toast("Empreinte copiée"))
                    .catch((error) => toast(String(error)))
                }
              >
                <Copy size={13} />
              </button>
            </div>
          )}
        </div>
        <Field label="Note associée au document">
          <textarea
            rows={3}
            maxLength={5000}
            value={current.caption}
            onChange={(event) =>
              saveQueue.patch(key, { caption: event.target.value })
            }
          />
        </Field>
        <Field label="Fiche associée">
          <select
            value={current.entity_id || ""}
            onChange={(event) => {
              saveQueue.patch(key, { entity_id: event.target.value || null });
            }}
          >
            <option value="">Bibliothèque documentaire</option>
            {entities.map((entity) => (
              <option key={entity.id} value={entity.id}>
                {entity.title}
              </option>
            ))}
          </select>
        </Field>
        <SaveFeedback resourceKey={key} />
        <h3>Commentaires du document</h3>
        <Comments
          key={current.id}
          documentId={current.id}
          entities={entities}
          onOpenEntity={onOpenEntity}
          onChange={onChanged}
        />
        {remove && (
          <div className="confirm-inline">
            <p>
              Retirer ce document ? Son original sera conservé dans la
              corbeille.
            </p>
            <div className="button-row">
              <button onClick={() => setRemove(false)}>Annuler</button>
              <button
                className="danger"
                onClick={async () => {
                  try {
                    await saveQueue.flush(key);
                    const latest = saveQueue.draft<DocumentRecord>(key)!;
                    await mutation("/documents/" + current.id + "/trash", {
                      mutation_id: uuid(),
                      expected_version: latest.version,
                    });
                    onChanged();
                    onClose();
                  } catch (failure) {
                    toast(
                      failure instanceof Error
                        ? failure.message
                        : "Suppression impossible",
                    );
                  }
                }}
              >
                Retirer le document
              </button>
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
