import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ReactFlowProvider } from "@xyflow/react";
import {
  FolderOpen,
  LayoutDashboard,
  List,
  FileText,
  History,
  Plus,
  Settings2,
  LogOut,
  DatabaseBackup,
  Hand,
  MousePointer2,
  Group,
  Ungroup,
  Maximize,
  Workflow,
  Minus,
  Layers,
  Trash2,
  RotateCcw,
  PanelLeftClose,
  PanelLeftOpen,
  Network,
} from "lucide-react";
import {
  api,
  mutation,
  onAuthenticationExpired,
  setSession,
  useMutationId,
} from "./api";
import { saveQueue, useSaveEntry, useSaveStatus } from "./saveQueue";
import { CoreSuggestions } from "./CoreSuggestions";
import { Library } from "./Library";
import { Canvas, type CanvasActions } from "./Canvas";
import { EntityPanel, ActivityList } from "./EntityPanel";
import { DocumentList } from "./Documents";
import { RelationEditor } from "./RelationEditor";
import { NewEntity } from "./NewEntity";
import { CaseManager, CaseSettings, Backups } from "./CaseManager";
import {
  Empty,
  Field,
  Modal,
  SaveFeedback,
  Spinner,
  ToastProvider,
} from "./ui";
import {
  uuid,
  type Board,
  type BoardGroup,
  type DocumentRecord,
  type EntitySummary,
  type Investigation,
  type Relation,
  type Session,
} from "./types";

export function App() {
  const [session, updateSession] = useState<Session | null | undefined>(
      undefined,
    ),
    [toast, setToast] = useState("");
  const notify = useCallback((message: string) => setToast(message), []);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(""), 6500);
    return () => clearTimeout(timer);
  }, [toast]);
  useEffect(() => {
    api<Session>("/me")
      .then((value) => {
        setSession(value);
        updateSession(value);
        void saveQueue.start();
      })
      .catch(() => updateSession(null));
    return onAuthenticationExpired(() => {
      saveQueue.pause();
      updateSession(null);
    });
  }, []);
  return (
    <ToastProvider value={notify}>
      {session === undefined ? (
        <Spinner />
      ) : session === null ? (
        <Login
          onLogin={(value) => {
            setSession(value);
            updateSession(value);
            void saveQueue.start();
          }}
        />
      ) : (
        <Workspace
          session={session}
          onLogout={async () => {
            await saveQueue.flushAll();
            if (saveQueue.pendingCount()) {
              notify("Des modifications attendent encore leur sauvegarde.");
              return;
            }
            await mutation("/logout", {});
            saveQueue.pause();
            updateSession(null);
          }}
          notify={notify}
        />
      )}
      {toast && (
        <div role="status" className="toast" onClick={() => setToast("")}>
          {toast}
        </div>
      )}
    </ToastProvider>
  );
}
function Login({ onLogin }: { onLogin: (session: Session) => void }) {
  const [password, setPassword] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <main className="login-page">
      <form
        className="login-card"
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          setError("");
          try {
            onLogin(await mutation<Session>("/login", { password }));
          } catch (error) {
            setError((error as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="app-mark">
          <Network size={25} />
        </div>
        <span className="eyebrow">ESPACE D’INVESTIGATION LOCAL</span>
        <h1>
          OSINT
          <br />
          Investigation Board
        </h1>
        <p>Vos enquêtes, leurs sources et leurs connexions.</p>
        <Field label="Mot de passe">
          <input
            type="password"
            autoComplete="current-password"
            autoFocus
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </Field>
        {error && (
          <p role="alert" className="inline-error">
            {error}
          </p>
        )}
        <button className="primary" disabled={busy}>
          {busy ? "Connexion…" : "Ouvrir l’espace de travail"}
        </button>
        <small>Coffre chiffré · Déverrouillage local</small>
      </form>
    </main>
  );
}
function Workspace({
  session,
  onLogout,
  notify,
}: {
  session: Session;
  onLogout: () => Promise<void>;
  notify: (message: string) => void;
}) {
  const [item, setItem] = useState<Investigation | null>(null),
    [boards, setBoards] = useState<Board[]>([]),
    [boardId, setBoardId] = useState(""),
    [entities, setEntities] = useState<EntitySummary[]>([]),
    [documents, setDocuments] = useState<DocumentRecord[]>([]),
    [relations, setRelations] = useState<Relation[]>([]);
  const [section, setSection] = useState("board"),
    [manager, setManager] = useState(false),
    [settings, setSettings] = useState(false),
    [backups, setBackups] = useState(false),
    [newEntity, setNewEntity] = useState(false),
    [views, setViews] = useState(false),
    [trash, setTrash] = useState(false),
    [library, setLibrary] = useState(true);
  const [panel, setPanel] = useState<{ id: string; tab: string } | null>(null),
    [relationEditor, setRelationEditor] = useState<{
      relation?: Relation;
      source?: string;
      target?: string;
    } | null>(null),
    [group, setGroup] = useState<BoardGroup | null>(null),
    [groupName, setGroupName] = useState<string | null>(null),
    [tool, setTool] = useState<"pan" | "select">("pan"),
    [selected, setSelected] = useState<string[]>([]),
    [filter, setFilter] = useState<Set<string> | null>(null),
    [loading, setLoading] = useState(false),
    [error, setError] = useState("");
  const canvas = useRef<CanvasActions>(null),
    currentCase = useRef(""),
    pendingPlace = useRef<string | null>(null);
  const save = useSaveStatus();
  const board = boards.find((value) => value.id === boardId);
  useSaveEntry(board ? "board:" + board.id : undefined);
  const boardDraft = board
    ? saveQueue.draft<Board>("board:" + board.id) || board
    : undefined;
  const placed = useMemo(
    () =>
      new Set(
        boardDraft?.state.placements.map((value) => value.entity_id) || [],
      ),
    [boardDraft?.state],
  );
  const refresh = useCallback(async () => {
    const id = currentCase.current;
    if (!id) return;
    try {
      const [nextEntities, nextDocuments, nextRelations] = await Promise.all([
        api<EntitySummary[]>("/cases/" + id + "/entities"),
        api<DocumentRecord[]>("/cases/" + id + "/documents"),
        api<Relation[]>("/cases/" + id + "/relations"),
      ]);
      if (id !== currentCase.current) return;
      setEntities(nextEntities);
      setDocuments(nextDocuments);
      setRelations(nextRelations);
    } catch (error) {
      notify((error as Error).message);
    }
  }, [notify]);
  const openCase = useCallback(
    async (value: Investigation) => {
      await saveQueue.flushAll();
      currentCase.current = value.id;
      setItem(value);
      setBoards([]);
      setEntities([]);
      setDocuments([]);
      setRelations([]);
      setBoardId("");
      setPanel(null);
      setManager(false);
      setLoading(true);
      setError("");
      setSection(window.innerWidth < 700 ? "list" : "board");
      try {
        const next = await api<Board[]>("/cases/" + value.id + "/boards");
        if (currentCase.current !== value.id) return;
        next.forEach((view) => saveQueue.seed("board", view, value.id));
        setBoards(next);
        setBoardId(next[0]?.id || "");
        await refresh();
      } catch (error) {
        setError((error as Error).message);
      } finally {
        setLoading(false);
      }
    },
    [refresh],
  );
  useEffect(
    () =>
      saveQueue.onSaved((kind, resource) => {
        if (kind === "case" && resource.id === currentCase.current)
          setItem(resource as Investigation);
        if (
          "investigation_id" in resource &&
          resource.investigation_id === currentCase.current
        ) {
          if (kind === "entity")
            setEntities((values) =>
              values.map((value) =>
                value.id === resource.id ? (resource as EntitySummary) : value,
              ),
            );
          if (kind === "board")
            setBoards((values) =>
              values.map((value) =>
                value.id === resource.id ? (resource as Board) : value,
              ),
            );
          if (kind === "relation")
            setRelations((values) =>
              values.map((value) =>
                value.id === resource.id ? (resource as Relation) : value,
              ),
            );
          if (kind === "document") {
            setDocuments((values) =>
              values.map((value) =>
                value.id === resource.id ? (resource as DocumentRecord) : value,
              ),
            );
            void refresh();
          }
        }
      }),
    [refresh],
  );
  useEffect(() => {
    if (
      pendingPlace.current &&
      canvas.current &&
      entities.some((value) => value.id === pendingPlace.current)
    ) {
      canvas.current.place(pendingPlace.current);
      pendingPlace.current = null;
    }
  }, [entities, section, boardId]);
  const open = useCallback(
    (id: string, tab = "general") => setPanel({ id, tab }),
    [],
  );
  const place = useCallback(
    (id: string, point?: { x: number; y: number }) => {
      if (section !== "board") {
        pendingPlace.current = id;
        setSection("board");
      } else canvas.current?.place(id, point);
    },
    [section],
  );
  const focus = useCallback((id: string) => {
    setSection("board");
    setTimeout(() => canvas.current?.focus(id), 0);
  }, []);
  const openRelation = useCallback(
    (relation: Relation) => setRelationEditor({ relation }),
    [],
  );
  const connect = useCallback(
    (source: string, target: string) => setRelationEditor({ source, target }),
    [],
  );
  const newRelation = useCallback(
    (source: string) => setRelationEditor({ source }),
    [],
  );
  return (
    <div className="app-shell">
      <header className="app-header">
        <button
          className="brand"
          onClick={() => setManager(true)}
          aria-label="Gestionnaire des enquêtes"
        >
          <span className="app-mark">
            <Network size={20} />
          </span>
          <span>
            OSINT <strong>Investigation Board</strong>
          </span>
        </button>
        <div className="header-divider" />
        <button className="case-switch" onClick={() => setManager(true)}>
          <FolderOpen size={16} />
          <span>{item?.title || "Enquêtes"}</span>
        </button>
        <div className="header-spacer" />
        <span
          className={
            "global-save " + (save.errors.length ? "warning-text" : "")
          }
        >
          {save.errors.length
            ? "Sauvegarde à vérifier"
            : save.pending
              ? "Enregistrement…"
              : "Enregistré"}
        </span>
        <button
          className="icon-button"
          title="Sauvegardes"
          onClick={() => setBackups(true)}
        >
          <DatabaseBackup size={18} />
        </button>
        <button
          className="icon-button"
          title="Déconnexion"
          onClick={() => {
            void onLogout();
          }}
        >
          <LogOut size={17} />
        </button>
      </header>
      {!item ? (
        <CaseManager onOpen={openCase} />
      ) : (
        <>
          <div className="workspace-bar">
            <nav className="workspace-nav">
              {[
                { id: "board", label: "Tableau", icon: LayoutDashboard },
                { id: "list", label: "Fiches", icon: List },
                { id: "documents", label: "Documents", icon: FileText },
                { id: "core", label: "Suggestions Core", icon: Network },
                { id: "history", label: "Journal", icon: History },
              ].map((tab) => (
                <button
                  key={tab.id}
                  className={section === tab.id ? "selected" : ""}
                  onClick={() => setSection(tab.id)}
                >
                  <tab.icon size={15} />
                  <span>{tab.label}</span>
                </button>
              ))}
            </nav>
            <div className="workspace-actions">
              <span className="entity-total">{entities.length} fiches</span>
              <button
                className="icon-button"
                title="Corbeille de l’enquête"
                onClick={() => setTrash(true)}
              >
                <Trash2 size={16} />
              </button>
              <button
                className="icon-button"
                title="Paramètres de l’enquête"
                onClick={() => setSettings(true)}
              >
                <Settings2 size={17} />
              </button>
              <button className="primary" onClick={() => setNewEntity(true)}>
                <Plus size={16} />
                <span>Nouvelle fiche</span>
              </button>
            </div>
          </div>
          {error && <div className="notice warning">{error}</div>}
          {loading ? (
            <Spinner />
          ) : (
            <div className={"workspace-content " + (panel ? "with-panel" : "")}>
              {(section === "board" || section === "list") && (
                <div
                  className={
                    "library-wrap " +
                    (section === "list" ? "list-mode" : "") +
                    (!library && section === "board" ? " collapsed" : "")
                  }
                >
                  <Library
                    key={item.id}
                    caseId={item.id}
                    entities={entities}
                    placed={placed}
                    onOpen={open}
                    onPlace={place}
                    onFocus={focus}
                    onNew={() => setNewEntity(true)}
                    onFilter={setFilter}
                  />
                </div>
              )}
              {section === "board" && (
                <div className="canvas-workspace">
                  <div className="canvas-toolbar">
                    <button
                      className="icon-button"
                      title="Bibliothèque des fiches"
                      onClick={() => setLibrary((value) => !value)}
                    >
                      {library ? (
                        <PanelLeftClose size={16} />
                      ) : (
                        <PanelLeftOpen size={16} />
                      )}
                    </button>
                    <button
                      className="view-switch"
                      onClick={() => setViews(true)}
                    >
                      <Layers size={15} />
                      {board?.title || "Créer une vue"}
                    </button>
                    <div className="toolbar-separator" />
                    <button
                      className={
                        "icon-button " + (tool === "pan" ? "selected" : "")
                      }
                      title="Déplacer le tableau"
                      onClick={() => setTool("pan")}
                    >
                      <Hand size={16} />
                    </button>
                    <button
                      className={
                        "icon-button " + (tool === "select" ? "selected" : "")
                      }
                      title="Sélection multiple"
                      onClick={() => setTool("select")}
                    >
                      <MousePointer2 size={16} />
                    </button>
                    <button
                      className="icon-button"
                      title="Cadrer les fiches"
                      onClick={() => canvas.current?.fit()}
                    >
                      <Maximize size={16} />
                    </button>
                    <button
                      className="icon-button"
                      title="Réorganisation automatique"
                      onClick={() => canvas.current?.arrange()}
                    >
                      <Workflow size={17} />
                    </button>
                    <div className="toolbar-separator" />
                    <button
                      className="icon-button"
                      title="Grouper la sélection"
                      disabled={!selected.length}
                      onClick={() => setGroupName("Nouveau groupe")}
                    >
                      <Group size={17} />
                    </button>
                    <button
                      className="icon-button"
                      title="Dégrouper la sélection"
                      disabled={!selected.length}
                      onClick={() => canvas.current?.ungroup()}
                    >
                      <Ungroup size={17} />
                    </button>
                    <button
                      className="icon-button"
                      title="Retirer les fiches sélectionnées de cette vue"
                      disabled={!selected.length}
                      onClick={() => canvas.current?.remove()}
                    >
                      <Minus size={17} />
                    </button>
                    {board && (
                      <span className="canvas-save">
                        <SaveFeedback resourceKey={"board:" + board.id} />
                      </span>
                    )}
                  </div>
                  {board ? (
                    <ReactFlowProvider key={board.id}>
                      <Canvas
                        ref={canvas}
                        key={board.id}
                        board={board}
                        entities={entities}
                        relations={relations}
                        filter={filter}
                        tool={tool}
                        onOpen={open}
                        onConnect={connect}
                        onRelation={openRelation}
                        onSelection={setSelected}
                        onEditGroup={setGroup}
                      />
                    </ReactFlowProvider>
                  ) : (
                    <Empty>
                      <button onClick={() => setViews(true)}>
                        Créer une vue
                      </button>
                    </Empty>
                  )}
                  <div className="canvas-hint">
                    Glissez une fiche depuis la bibliothèque · Maj pour
                    sélectionner · Reliez les points des cartes
                  </div>
                </div>
              )}
              {section === "core" && <main className="workspace-page"><CoreSuggestions caseId={item.id} entities={entities} onChanged={refresh} /></main>}
              {section === "documents" && (
                <main className="workspace-page">
                  <h1>Bibliothèque documentaire</h1>
                  <DocumentList
                    caseId={item.id}
                    documents={documents}
                    entities={entities}
                    uploadLimit={session.upload_limit}
                    onChanged={refresh}
                    onOpenEntity={open}
                  />
                </main>
              )}
              {section === "history" && (
                <main className="workspace-page">
                  <h1>Journal de l’enquête</h1>
                  <ActivityList
                    caseId={item.id}
                    version={entities.reduce(
                      (sum, value) => sum + value.version,
                      0,
                    )}
                  />
                </main>
              )}
              {panel && (
                <EntityPanel
                  key={panel.id}
                  caseId={item.id}
                  entityId={panel.id}
                  initialTab={panel.tab}
                  entities={entities}
                  documents={documents}
                  relations={relations}
                  uploadLimit={session.upload_limit}
                  onClose={() => setPanel(null)}
                  onOpen={open}
                  onRelation={openRelation}
                  onNewRelation={newRelation}
                  onChanged={refresh}
                  onDeleted={() => {
                    setPanel(null);
                    void refresh();
                  }}
                />
              )}
            </div>
          )}
        </>
      )}
      {manager && (
        <CaseManager onOpen={openCase} onClose={() => setManager(false)} />
      )}
      {settings && item && (
        <CaseSettings
          item={item}
          onClose={() => setSettings(false)}
          onChanged={() => {}}
          onDeleted={() => {
            setSettings(false);
            setItem(null);
            currentCase.current = "";
          }}
        />
      )}
      {backups && <Backups onClose={() => setBackups(false)} />}
      {newEntity && item && (
        <NewEntity
          caseId={item.id}
          onClose={() => setNewEntity(false)}
          onCreated={(entity, add) => {
            setEntities((values) => [...values, entity]);
            setNewEntity(false);
            open(entity.id);
            if (add) {
              pendingPlace.current = entity.id;
              setSection("board");
            }
          }}
        />
      )}
      {relationEditor && item && (
        <RelationEditor
          caseId={item.id}
          {...relationEditor}
          entities={entities}
          documents={documents}
          onClose={() => setRelationEditor(null)}
          onChanged={refresh}
        />
      )}
      {views && item && (
        <ViewManager
          caseId={item.id}
          current={boardId}
          onClose={() => setViews(false)}
          onSelect={async (value) => {
            await saveQueue.flushAll();
            saveQueue.seed("board", value, item.id);
            setBoards((values) => [
              ...values.filter((view) => view.id !== value.id),
              value,
            ]);
            setBoardId(value.id);
            setSelected([]);
            setViews(false);
          }}
        />
      )}
      {trash && item && (
        <Trash
          caseId={item.id}
          onClose={() => setTrash(false)}
          onChanged={refresh}
          notify={notify}
        />
      )}
      {groupName !== null && (
        <Modal
          title="Grouper les fiches sélectionnées"
          onClose={() => setGroupName(null)}
        >
          <form
            className="form-stack"
            onSubmit={(event) => {
              event.preventDefault();
              canvas.current?.group(groupName);
              setGroupName(null);
            }}
          >
            <Field label="Nom du groupe">
              <input
                autoFocus
                required
                value={groupName}
                onChange={(event) => setGroupName(event.target.value)}
              />
            </Field>
            <button className="primary">Créer le groupe</button>
          </form>
        </Modal>
      )}
      {group && (
        <Modal title="Modifier le groupe" onClose={() => setGroup(null)}>
          <form
            className="form-stack"
            onSubmit={(event) => {
              event.preventDefault();
              canvas.current?.editGroup(group.id, {
                title: group.title,
                color: group.color,
              });
              setGroup(null);
            }}
          >
            <Field label="Titre">
              <input
                required
                value={group.title}
                onChange={(event) =>
                  setGroup({ ...group, title: event.target.value })
                }
              />
            </Field>
            <Field label="Couleur">
              <input
                type="color"
                value={group.color}
                onChange={(event) =>
                  setGroup({ ...group, color: event.target.value })
                }
              />
            </Field>
            <button className="primary">Appliquer</button>
          </form>
        </Modal>
      )}
    </div>
  );
}
function ViewManager({
  caseId,
  current,
  onClose,
  onSelect,
}: {
  caseId: string;
  current: string;
  onClose: () => void;
  onSelect: (board: Board) => void;
}) {
  const requestId = useMutationId();
  const [boards, setBoards] = useState<Board[]>([]),
    [title, setTitle] = useState(""),
    [error, setError] = useState("");
  const load = () =>
    api<Board[]>("/cases/" + caseId + "/boards?include_deleted=true")
      .then(setBoards)
      .catch((error) => setError(error.message));
  useEffect(() => {
    void load();
  }, [caseId]);
  return (
    <Modal title="Vues de l’enquête" onClose={onClose}>
      <div className="form-stack">
        {error && <p className="inline-error">{error}</p>}
        {boards.map((board) => (
          <ViewRow
            key={board.id}
            board={board}
            current={board.id === current}
            onSelect={onSelect}
            onChanged={load}
            onError={setError}
          />
        ))}
        <form
          className="inline-form"
          onSubmit={async (event) => {
            event.preventDefault();
            try {
              onSelect(
                await mutation<Board>("/cases/" + caseId + "/boards", {
                  mutation_id: requestId({ title }),
                  title,
                }),
              );
            } catch (error) {
              setError((error as Error).message);
            }
          }}
        >
          <input
            required
            placeholder="Nom de la nouvelle vue"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
          />
          <button className="primary">
            <Plus size={16} />
            Créer
          </button>
        </form>
      </div>
    </Modal>
  );
}
function ViewRow({
  board,
  current,
  onSelect,
  onChanged,
  onError,
}: {
  board: Board;
  current: boolean;
  onSelect: (board: Board) => void;
  onChanged: () => void;
  onError: (error: string) => void;
}) {
  const [title, setTitle] = useState(board.title);
  return (
    <div className="view-row">
      <input
        aria-label="Titre de la vue"
        value={title}
        disabled={!!board.deleted_at}
        onChange={(event) => setTitle(event.target.value)}
        onBlur={async () => {
          if (!title.trim() || title === board.title) return;
          try {
            saveQueue.seed("board", board, board.investigation_id);
            saveQueue.patch("board:" + board.id, { title });
            await saveQueue.flush("board:" + board.id);
            onChanged();
          } catch (error) {
            onError((error as Error).message);
          }
        }}
      />
      {board.deleted_at ? (
        <button
          onClick={async () => {
            try {
              await mutation("/boards/" + board.id + "/restore", {
                mutation_id: uuid(),
                expected_version: board.version,
              });
              onChanged();
            } catch (error) {
              onError((error as Error).message);
            }
          }}
        >
          <RotateCcw size={14} />
        </button>
      ) : (
        <>
          <button onClick={() => onSelect(board)}>
            {current ? "Vue actuelle" : "Ouvrir"}
          </button>
          <button
            className="icon-button"
            title="Supprimer la vue"
            disabled={current}
            onClick={async () => {
              try {
                await mutation("/boards/" + board.id + "/trash", {
                  mutation_id: uuid(),
                  expected_version: board.version,
                });
                onChanged();
              } catch (error) {
                onError((error as Error).message);
              }
            }}
          >
            <Trash2 size={14} />
          </button>
        </>
      )}
    </div>
  );
}
function Trash({
  caseId,
  onClose,
  onChanged,
  notify,
}: {
  caseId: string;
  onClose: () => void;
  onChanged: () => void;
  notify: (message: string) => void;
}) {
  const [entities, setEntities] = useState<EntitySummary[]>([]),
    [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const load = async () => {
    const [a, b] = await Promise.all([
      api<EntitySummary[]>("/cases/" + caseId + "/entities?deleted=true"),
      api<DocumentRecord[]>("/cases/" + caseId + "/documents?deleted=true"),
    ]);
    setEntities(a);
    setDocuments(b);
  };
  useEffect(() => {
    void load().catch((error) => notify(error.message));
  }, [caseId]);
  const restore = async (kind: string, id: string, version: number) => {
    try {
      await mutation("/" + kind + "/" + id + "/restore", {
        mutation_id: uuid(),
        expected_version: version,
      });
      await load();
      onChanged();
    } catch (error) {
      notify((error as Error).message);
    }
  };
  return (
    <Modal title="Corbeille de l’enquête" onClose={onClose}>
      <div className="form-stack">
        {[
          ...entities.map((entity) => ({
            ...entity,
            kind: "entities",
            label: entity.title,
          })),
          ...documents.map((document) => ({
            ...document,
            kind: "documents",
            label: document.filename,
          })),
        ].map((item) => (
          <div className="backup-row" key={item.id}>
            <span>{item.label}</span>
            <button onClick={() => restore(item.kind, item.id, item.version)}>
              <RotateCcw size={14} />
              Restaurer
            </button>
          </div>
        ))}
        {!entities.length && !documents.length && (
          <Empty>Aucun élément supprimé.</Empty>
        )}
      </div>
    </Modal>
  );
}
