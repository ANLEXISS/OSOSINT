import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  X,
  AlertCircle,
  Check,
  LoaderCircle,
  UserRound,
  Building2,
  MapPin,
  AtSign,
  Network,
  FileText,
  CalendarDays,
  StickyNote,
} from "lucide-react";
import {
  entityColors,
  entityLabels,
  type EntityType,
} from "./types";
import { saveQueue, useSaveEntry } from "./saveQueue";

const ToastContext = createContext<(message: string) => void>(() => undefined);
export const ToastProvider = ToastContext.Provider;
export const useToast = () => useContext(ToastContext);
const icons = {
  person: UserRound,
  organization: Building2,
  place: MapPin,
  identity: AtSign,
  infrastructure: Network,
  document: FileText,
  event: CalendarDays,
  note: StickyNote,
};
export function EntityIcon({
  type,
  size = 17,
}: {
  type: EntityType;
  size?: number;
}) {
  const Icon = icons[type];
  return (
    <Icon
      size={size}
      aria-label={entityLabels[type]}
      color={entityColors[type]}
    />
  );
}
export function Modal({
  title,
  children,
  onClose,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    ref.current?.focus();
    const keydown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        closeRef.current();
      }
      if (event.key === "Tab") {
        const controls = ref.current?.querySelectorAll<HTMLElement>(
          'button:not([disabled]),input:not([disabled]),textarea,select,a[href],[tabindex="0"]',
        );
        if (!controls?.length) return;
        const first = controls[0],
          last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    ref.current?.addEventListener("keydown", keydown);
    const current = ref.current;
    return () => {
      current?.removeEventListener("keydown", keydown);
      previous?.focus();
    };
  }, []);
  return (
    <div
      className="modal-backdrop"
      onPointerDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className={"modal " + (wide ? "modal-wide" : "")}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        ref={ref}
      >
        <header className="modal-header">
          <h2>{title}</h2>
          <button className="icon-button" onClick={onClose} aria-label="Fermer">
            <X size={19} />
          </button>
        </header>
        <div className="modal-content">{children}</div>
      </div>
    </div>
  );
}
export function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
}) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  );
}
export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty-state">{children}</div>;
}
export function Spinner({ label = "Chargement" }: { label?: string }) {
  return (
    <div className="loading">
      <LoaderCircle size={18} className="spin" />
      {label}
    </div>
  );
}
export function TagsEditor({
  value,
  onChange,
}: {
  value: string[];
  onChange: (tags: string[]) => void;
}) {
  const [draft, setDraft] = useState("");
  const add = () => {
    const item = draft.trim();
    if (item && !value.includes(item)) onChange([...value, item]);
    setDraft("");
  };
  return (
    <div className="tag-editor">
      <div className="tags">
        {value.map((tag) => (
          <span className="tag" key={tag}>
            {tag}
            <button
              type="button"
              onClick={() => onChange(value.filter((item) => item !== tag))}
              aria-label={"Retirer " + tag}
            >
              <X size={11} />
            </button>
          </span>
        ))}
      </div>
      <input
        value={draft}
        placeholder="Ajouter une étiquette"
        maxLength={80}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={add}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            add();
          }
        }}
      />
    </div>
  );
}
export function SaveFeedback({ resourceKey }: { resourceKey: string }) {
  const entry = useSaveEntry(resourceKey);
  if (!entry) return null;
  if (entry.conflict)
    return (
      <div className="save-conflict" role="alert">
        <AlertCircle size={17} />
        <div>
          <strong>Cette fiche a changé dans une autre fenêtre.</strong>
          <p>Choisissez la version à conserver pour les champs modifiés.</p>
          <details>
            <summary>Comparer les modifications</summary>
            <div className="compare-columns">
              <div>
                <b>Version du serveur</b>
                <pre>{JSON.stringify(entry.conflict, null, 2)}</pre>
              </div>
              <div>
                <b>Votre modification</b>
                <pre>
                  {JSON.stringify(
                    { ...entry.inflight?.changes, ...entry.pending },
                    null,
                    2,
                  )}
                </pre>
              </div>
            </div>
          </details>
          <div className="button-row">
            <button onClick={() => saveQueue.resolve(resourceKey, false)}>
              Charger la version du serveur
            </button>
            <button
              className="primary"
              onClick={() => saveQueue.resolve(resourceKey, true)}
            >
              Conserver mes modifications
            </button>
          </div>
        </div>
      </div>
    );
  if (entry.error || entry.localError)
    return (
      <div className="notice warning" role="alert">
        <AlertCircle size={16} />
        <span>
          {entry.error ||
            "La copie locale ne peut pas être stockée. Gardez cette page ouverte pendant l’enregistrement."}
        </span>
        <button onClick={() => void saveQueue.flush(resourceKey)}>
          Réessayer
        </button>
      </div>
    );
  if (entry.busy || entry.inflight || Object.keys(entry.pending).length)
    return (
      <span className="save-state">
        <LoaderCircle size={13} className="spin" />
        Enregistrement…
      </span>
    );
  return (
    <span className="save-state saved">
      <Check size={13} />
      Enregistré
    </span>
  );
}
export async function copyText(text: string): Promise<void> {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const input = document.createElement("textarea");
  input.value = text;
  input.style.position = "fixed";
  input.style.opacity = "0";
  document.body.append(input);
  input.select();
  const copied = document.execCommand("copy");
  input.remove();
  if (!copied)
    throw new Error(
      "La copie automatique est indisponible. Sélectionnez le texte à copier.",
    );
}
