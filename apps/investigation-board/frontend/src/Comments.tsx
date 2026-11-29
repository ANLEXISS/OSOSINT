import { useEffect, useRef, useState } from "react";
import { readStored, writeStored } from "./browserCrypto";
import { Send, X } from "lucide-react";
import { api, mutation } from "./api";
import { Empty, useToast } from "./ui";
import {
  commentLabels,
  displayDate,
  uuid,
  type Comment,
  type EntitySummary,
} from "./types";

interface Draft {
  body: string;
  kind: Comment["kind"];
  mentions: string[];
}
export function Comments({
  entityId,
  documentId,
  entities,
  onOpenEntity,
  onChange,
}: {
  entityId?: string;
  documentId?: string;
  entities: EntitySummary[];
  onOpenEntity: (id: string) => void;
  onChange?: () => void;
}) {
  const path = documentId
    ? "/documents/" + documentId + "/comments"
    : "/entities/" + entityId + "/comments";
  const draftKey = "oib.comment." + (documentId || entityId);
  const [comments, setComments] = useState<Comment[]>([]);
  const [draft, setDraft] = useState<Draft>(() => {
    try {
      const stored = readStored<Draft | null>(draftKey, null);
      return stored &&
        typeof stored.body === "string" &&
        Array.isArray(stored.mentions)
        ? stored
        : { body: "", kind: "observation", mentions: [] };
    } catch {
      return { body: "", kind: "observation", mentions: [] };
    }
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const previousAttempt = useRef<{ signature: string; id: string } | null>(
    null,
  );
  const toast = useToast();
  useEffect(() => {
    let active = true;
    api<Comment[]>(path)
      .then((value) => {
        if (active) setComments(value);
      })
      .catch(() => {
        if (active) setError("Commentaires indisponibles");
      });
    return () => {
      active = false;
    };
  }, [path]);
  const update = (values: Partial<Draft>) => {
    const next = { ...draft, ...values };
    setDraft(next);
    try {
      writeStored(draftKey, next);
    } catch {
      /* Server submission remains available. */
    }
  };
  const submit = async () => {
    if (!draft.body.trim()) return;
    setBusy(true);
    setError("");
    const signature = JSON.stringify(draft);
    const identifier =
      previousAttempt.current?.signature === signature
        ? previousAttempt.current.id
        : uuid();
    previousAttempt.current = { signature, id: identifier };
    try {
      const comment = await mutation<Comment>(path, {
        mutation_id: identifier,
        ...draft,
      });
      setComments((current) =>
        current.some((item) => item.id === comment.id)
          ? current
          : [...current, comment],
      );
      setDraft({ body: "", kind: "observation", mentions: [] });
      localStorage.removeItem(draftKey);
      previousAttempt.current = null;
      onChange?.();
      toast("Commentaire enregistré");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Envoi interrompu");
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="comments-section">
      <div className="comment-compose">
        <select
          aria-label="Nature du commentaire"
          value={draft.kind}
          onChange={(event) =>
            update({ kind: event.target.value as Comment["kind"] })
          }
        >
          {Object.entries(commentLabels).map(([kind, label]) => (
            <option key={kind} value={kind}>
              {label}
            </option>
          ))}
        </select>
        <textarea
          aria-label="Nouveau commentaire"
          placeholder="Consigner une observation, une hypothèse ou une conclusion…"
          rows={4}
          maxLength={20000}
          value={draft.body}
          disabled={busy}
          onChange={(event) => update({ body: event.target.value })}
        />
        <div className="mention-chips">
          {draft.mentions.map((id) => (
            <span className="tag" key={id}>
              @{entities.find((entity) => entity.id === id)?.title || "Fiche"}
              <button
                aria-label="Retirer la mention"
                onClick={() =>
                  update({
                    mentions: draft.mentions.filter((item) => item !== id),
                  })
                }
              >
                <X size={11} />
              </button>
            </span>
          ))}
        </div>
        <div className="comment-actions">
          <select
            aria-label="Mentionner une fiche"
            value=""
            onChange={(event) => {
              if (
                event.target.value &&
                !draft.mentions.includes(event.target.value)
              )
                update({ mentions: [...draft.mentions, event.target.value] });
            }}
          >
            <option value="">Mentionner une fiche…</option>
            {entities.map((entity) => (
              <option key={entity.id} value={entity.id}>
                {entity.title}
              </option>
            ))}
          </select>
          <button
            className="primary"
            disabled={busy || !draft.body.trim()}
            onClick={() => void submit()}
          >
            <Send size={14} />
            {busy ? "Envoi…" : "Publier"}
          </button>
        </div>
        {error && (
          <p className="inline-error" role="alert">
            {error}
          </p>
        )}
      </div>
      <div className="comment-feed">
        {comments.length ? (
          comments.map((comment) => (
            <article className="comment" key={comment.id}>
              <div className="comment-heading">
                <strong>{comment.author}</strong>
                <span className={"kind-badge kind-" + comment.kind}>
                  {commentLabels[comment.kind]}
                </span>
                <time>{displayDate(comment.created_at)}</time>
              </div>
              <p>{comment.body}</p>
              <div className="mention-chips">
                {comment.mentions.map((id) => (
                  <button
                    className="mention"
                    key={id}
                    onClick={() => onOpenEntity(id)}
                  >
                    @
                    {entities.find((entity) => entity.id === id)?.title ||
                      "Fiche mentionnée"}
                  </button>
                ))}
              </div>
            </article>
          ))
        ) : (
          <Empty>Aucun commentaire enregistré.</Empty>
        )}
      </div>
    </section>
  );
}
