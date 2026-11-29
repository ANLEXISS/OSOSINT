import { Plus, Trash2, ExternalLink } from "lucide-react";
import { newSource, type DocumentRecord, type Source } from "./types";

export function SourcesEditor({
  value,
  documents,
  onChange,
}: {
  value: Source[];
  documents: DocumentRecord[];
  onChange: (sources: Source[]) => void;
}) {
  const change = (id: string, fields: Partial<Source>) =>
    onChange(
      value.map((source) =>
        source.id === id ? { ...source, ...fields } : source,
      ),
    );
  return (
    <div className="sources-editor">
      {value.map((source) => (
        <div className="source-row" key={source.id}>
          <div className="source-heading">
            <input
              aria-label="Référence de la source"
              placeholder="Référence, auteur ou description"
              value={source.label}
              onChange={(event) =>
                change(source.id, { label: event.target.value })
              }
            />
            <button
              className="icon-button danger-text"
              title="Retirer cette source"
              onClick={() =>
                onChange(value.filter((item) => item.id !== source.id))
              }
            >
              <Trash2 size={15} />
            </button>
          </div>
          <input
            aria-label="Adresse de la source"
            type="url"
            placeholder="https://… (facultatif)"
            value={source.url || ""}
            onChange={(event) =>
              change(source.id, { url: event.target.value || null })
            }
          />
          <div className="source-options">
            <select
              aria-label="Document justificatif"
              value={source.document_id || ""}
              onChange={(event) =>
                change(source.id, { document_id: event.target.value || null })
              }
            >
              <option value="">Document justificatif facultatif</option>
              {documents.map((document) => (
                <option value={document.id} key={document.id}>
                  {document.filename}
                </option>
              ))}
            </select>
            {source.url && /^https?:\/\//.test(source.url) && (
              <a
                href={source.url}
                target="_blank"
                rel="noopener noreferrer"
                className="icon-button"
                title="Ouvrir explicitement la source"
              >
                <ExternalLink size={15} />
              </a>
            )}
          </div>
          {source.external_id && (
            <small className="muted">
              {source.source_type} · {source.external_id}
            </small>
          )}
        </div>
      ))}
      <button
        className="text-button"
        onClick={() => onChange([...value, newSource()])}
      >
        <Plus size={14} />
        Ajouter une source
      </button>
    </div>
  );
}
