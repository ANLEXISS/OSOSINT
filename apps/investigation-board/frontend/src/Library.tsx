import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  GripVertical,
  Plus,
  Search,
  LocateFixed,
  SlidersHorizontal,
} from "lucide-react";
import { api } from "./api";
import { EntityIcon, Empty } from "./ui";
import {
  entityLabels,
  type EntitySummary,
  type SearchResult,
} from "./types";

interface Props {
  caseId: string;
  entities: EntitySummary[];
  placed: Set<string>;
  onOpen: (id: string) => void;
  onPlace: (id: string, point?: { x: number; y: number }) => void;
  onFocus: (id: string) => void;
  onNew: () => void;
  onFilter: (ids: Set<string> | null) => void;
}
export function Library({
  caseId,
  entities,
  placed,
  onOpen,
  onPlace,
  onFocus,
  onNew,
  onFilter,
}: Props) {
  const [query, setQuery] = useState("");
  const [type, setType] = useState("all");
  const [tag, setTag] = useState("all");
  const [status, setStatus] = useState("all");
  const [advanced, setAdvanced] = useState(false);
  const [results, setResults] = useState<SearchResult[] | null>(null);
  const [searchError, setSearchError] = useState("");
  const [scroll, setScroll] = useState(0);
  const [height, setHeight] = useState(600);
  const [ghost, setGhost] = useState<{
    entity: EntitySummary;
    x: number;
    y: number;
  } | null>(null);
  const drag = useRef<{ entity: EntitySummary; pointer: number } | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const observer = new ResizeObserver((entries) =>
      setHeight(entries[0].contentRect.height),
    );
    if (listRef.current) observer.observe(listRef.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    let active = true;
    setSearchError("");
    if (!query.trim()) {
      setResults(null);
      return;
    }
    const timer = setTimeout(() => {
      api<SearchResult[]>(
        "/cases/" + caseId + "/search?q=" + encodeURIComponent(query),
      )
        .then((value) => {
          if (active) setResults(value);
        })
        .catch(() => {
          if (active)
            setSearchError("La recherche est momentanément indisponible.");
        });
    }, 180);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [caseId, query]);
  const resultIds = useMemo(
    () => (results ? new Set(results.map((result) => result.entity_id)) : null),
    [results],
  );
  const filtered = useMemo(
    () =>
      entities.filter(
        (entity) =>
          (type === "all" || entity.type === type) &&
          (tag === "all" || entity.tags.includes(tag)) &&
          (status === "all" || entity.status === status) &&
          (!resultIds || resultIds.has(entity.id)),
      ),
    [entities, type, tag, status, resultIds],
  );
  const activeFilter = Boolean(
    query.trim() || type !== "all" || tag !== "all" || status !== "all",
  );
  useEffect(() => {
    onFilter(
      activeFilter ? new Set(filtered.map((entity) => entity.id)) : null,
    );
  }, [filtered, activeFilter, onFilter]);
  useEffect(() => {
    setScroll(0);
    if (listRef.current) listRef.current.scrollTop = 0;
  }, [query, type, tag, status]);
  const rowHeight = 83;
  const start = Math.max(0, Math.floor(scroll / rowHeight) - 5);
  const visible = filtered.slice(
    start,
    start + Math.ceil(height / rowHeight) + 10,
  );
  const tags = useMemo(
    () => Array.from(new Set(entities.flatMap((entity) => entity.tags))).sort(),
    [entities],
  );
  const statuses = useMemo(
    () => Array.from(new Set(entities.map((entity) => entity.status))).sort(),
    [entities],
  );
  return (
    <aside className="entity-library">
      <div className="library-heading">
        <div>
          <h2>Fiches</h2>
          <span>
            {activeFilter ? filtered.length + " / " : ""}
            {entities.length} dans l’enquête
          </span>
        </div>
        <button
          className="icon-button primary"
          onClick={onNew}
          title="Nouvelle fiche"
          aria-label="Nouvelle fiche"
        >
          <Plus size={18} />
        </button>
      </div>
      <label className="search-field">
        <Search size={16} />
        <input
          aria-label="Rechercher des fiches"
          placeholder="Rechercher dans l’enquête"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <button
          className={"icon-button " + (advanced ? "active" : "")}
          onClick={() => setAdvanced((value) => !value)}
          title="Filtres"
          aria-label="Filtres"
        >
          <SlidersHorizontal size={15} />
        </button>
      </label>
      <select
        aria-label="Type d’entité"
        value={type}
        onChange={(event) => setType(event.target.value)}
      >
        <option value="all">Tous les types</option>
        {Object.entries(entityLabels).map(([key, label]) => (
          <option value={key} key={key}>
            {label}
          </option>
        ))}
      </select>
      {advanced && (
        <div className="library-filters">
          <select
            aria-label="Étiquette"
            value={tag}
            onChange={(event) => setTag(event.target.value)}
          >
            <option value="all">Toutes les étiquettes</option>
            {tags.map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
          <select
            aria-label="Statut"
            value={status}
            onChange={(event) => setStatus(event.target.value)}
          >
            <option value="all">Tous les statuts</option>
            {statuses.map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
        </div>
      )}
      {searchError && <p className="inline-error">{searchError}</p>}
      <div
        className="library-scroll"
        ref={listRef}
        onScroll={(event) => setScroll(event.currentTarget.scrollTop)}
      >
        {!filtered.length ? (
          <Empty>Aucune fiche ne correspond à la recherche.</Empty>
        ) : (
          <div
            style={{
              height: filtered.length * rowHeight,
              position: "relative",
            }}
          >
            {visible.map((entity, index) => (
              <div
                key={entity.id}
                className={
                  "library-row " + (placed.has(entity.id) ? "placed" : "")
                }
                style={{
                  position: "absolute",
                  top: (start + index) * rowHeight,
                  height: rowHeight - 7,
                }}
                draggable
                onDragStart={(event) => {
                  event.dataTransfer.setData(
                    "application/oib-entity",
                    entity.id,
                  );
                  event.dataTransfer.effectAllowed = "copy";
                }}
              >
                <button
                  className="library-grip"
                  aria-label={"Glisser " + entity.title + " sur le tableau"}
                  onPointerDown={(event) => {
                    if (event.pointerType === "mouse") return;
                    event.preventDefault();
                    event.stopPropagation();
                    event.currentTarget.setPointerCapture(event.pointerId);
                    drag.current = { entity, pointer: event.pointerId };
                    setGhost({ entity, x: event.clientX, y: event.clientY });
                  }}
                  onPointerMove={(event) => {
                    if (drag.current?.pointer === event.pointerId) {
                      event.preventDefault();
                      setGhost({ entity, x: event.clientX, y: event.clientY });
                    }
                  }}
                  onPointerUp={(event) => {
                    if (drag.current?.pointer !== event.pointerId) return;
                    const target = document.elementFromPoint(
                      event.clientX,
                      event.clientY,
                    );
                    if (target?.closest(".board-canvas"))
                      onPlace(entity.id, {
                        x: event.clientX,
                        y: event.clientY,
                      });
                    drag.current = null;
                    setGhost(null);
                  }}
                  onPointerCancel={() => {
                    drag.current = null;
                    setGhost(null);
                  }}
                >
                  <GripVertical size={15} />
                </button>
                <button
                  className="library-card-content"
                  onClick={() => onOpen(entity.id)}
                >
                  <span className="library-card-title">
                    <EntityIcon type={entity.type} size={16} />
                    <strong>{entity.title}</strong>
                  </span>
                  <span className="library-card-summary">
                    {entity.summary || entityLabels[entity.type]}
                  </span>
                  <span className="library-card-status">{entity.status}</span>
                </button>
                <button
                  className="icon-button library-place"
                  onClick={() =>
                    placed.has(entity.id)
                      ? onFocus(entity.id)
                      : onPlace(entity.id)
                  }
                  title={
                    placed.has(entity.id)
                      ? "Centrer la fiche"
                      : "Placer sur ce tableau"
                  }
                  aria-label={
                    (placed.has(entity.id) ? "Centrer " : "Placer ") +
                    entity.title
                  }
                >
                  {placed.has(entity.id) ? (
                    <LocateFixed size={15} />
                  ) : (
                    <Plus size={16} />
                  )}
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
      <div className="library-help">
        Glissez une fiche sur le tableau, ou utilisez le bouton +.
      </div>
      {ghost &&
        createPortal(
          <div
            className="library-drag-preview"
            style={{ left: ghost.x + 14, top: ghost.y + 14 }}
          >
            <EntityIcon type={ghost.entity.type} />
            {ghost.entity.title}
          </div>,
          document.body,
        )}
    </aside>
  );
}
