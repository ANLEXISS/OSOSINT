import {
  createContext,
  forwardRef,
  memo,
  useCallback,
  useContext,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Handle,
  Position,
  NodeResizer,
  MarkerType,
  applyNodeChanges,
  useReactFlow,
  type Node,
  type NodeProps,
  type NodeChange,
  type Connection,
  type Edge,
} from "@xyflow/react";
import dagre from "@dagrejs/dagre";
import { Paperclip, ListChecks, MessageSquare, Flag } from "lucide-react";
import { EntityIcon, useToast } from "./ui";
import { saveQueue, useSaveEntry } from "./saveQueue";
import {
  entityColors,
  entityLabels,
  uuid,
  type Board,
  type BoardGroup,
  type BoardState,
  type EntitySummary,
  type Relation,
} from "./types";

const WIDTH = 284,
  HEIGHT = 156;
type CardNode = Node<{ entity: EntitySummary }, "entity">;
type GroupNode = Node<{ group: BoardGroup }, "group">;
type BoardNode = CardNode | GroupNode;
const CardActions = createContext<(id: string, tab?: string) => void>(
  () => undefined,
);
const PersistContext = createContext<() => void>(() => undefined);
const Card = memo(
  function Card({ data, selected }: NodeProps<CardNode>) {
    const entity = data.entity;
    const open = useContext(CardActions);
    return (
      <article
        className={"entity-card " + (selected ? "selected" : "")}
        style={{ borderLeftColor: entityColors[entity.type] }}
        data-entity-id={entity.id}
      >
        <Handle
          type="target"
          position={Position.Left}
          className="entity-port"
          aria-label={"Relier vers " + entity.title}
        />
        <div className="entity-card-header entity-drag-handle">
          <EntityIcon type={entity.type} />
          <strong title={entity.title}>{entity.title}</strong>
          {["high", "critical"].includes(entity.priority) && (
            <Flag size={12} className={"priority-" + entity.priority} />
          )}
        </div>
        <div className="entity-card-type">{entityLabels[entity.type]}</div>
        <p className="entity-card-summary">
          {entity.summary || "Résumé à renseigner"}
        </p>
        <div className="entity-card-footer">
          <div className="card-counters">
            <button
              className="nodrag nopan"
              onClick={(event) => {
                event.stopPropagation();
                open(entity.id, "documents");
              }}
              title={entity.document_count + " pièces jointes"}
            >
              <Paperclip size={12} />
              {entity.document_count}
            </button>
            <button
              className="nodrag nopan"
              onClick={(event) => {
                event.stopPropagation();
                open(entity.id, "checklists");
              }}
              title="Checklists"
            >
              <ListChecks size={13} />
              {entity.completed_tasks}/{entity.task_count}
            </button>
            <button
              className="nodrag nopan"
              onClick={(event) => {
                event.stopPropagation();
                open(entity.id, "comments");
              }}
              title={entity.comment_count + " commentaires"}
            >
              <MessageSquare size={12} />
              {entity.comment_count}
            </button>
          </div>
          <span className="card-status" title={entity.status}>
            {entity.status}
          </span>
        </div>
        <Handle
          type="source"
          position={Position.Right}
          className="entity-port"
          aria-label={"Relier " + entity.title}
        />
      </article>
    );
  },
  (previous, next) =>
    previous.data.entity === next.data.entity &&
    previous.selected === next.selected,
);
const Group = memo(function Group({ data, selected }: NodeProps<GroupNode>) {
  const persist = useContext(PersistContext);
  return (
    <div
      className={"board-group " + (selected ? "selected" : "")}
      style={{
        borderColor: data.group.color,
        backgroundColor: data.group.color + "12",
      }}
    >
      <NodeResizer
        isVisible={selected}
        minWidth={320}
        minHeight={210}
        onResizeEnd={persist}
        color={data.group.color}
      />
      <div className="group-title">{data.group.title}</div>
    </div>
  );
});
const nodeTypes = { entity: Card, group: Group };
export interface CanvasActions {
  place: (entityId: string, point?: { x: number; y: number }) => void;
  focus: (entityId: string) => void;
  arrange: () => void;
  group: (title: string) => void;
  ungroup: () => void;
  remove: () => void;
  fit: () => void;
  editGroup: (id: string, values: Partial<BoardGroup>) => void;
}
interface Props {
  board: Board;
  entities: EntitySummary[];
  relations: Relation[];
  filter: Set<string> | null;
  tool: "pan" | "select";
  onOpen: (id: string, tab?: string) => void;
  onConnect: (source: string, target: string) => void;
  onRelation: (relation: Relation) => void;
  onSelection: (ids: string[]) => void;
  onEditGroup: (group: BoardGroup) => void;
}
export const Canvas = forwardRef<CanvasActions, Props>(
  function Canvas(props, ref) {
    const {
      board,
      entities,
      relations,
      filter,
      tool,
      onOpen,
      onConnect,
      onRelation,
      onSelection,
      onEditGroup,
    } = props;
    const key = "board:" + board.id;
    const entry = useSaveEntry(key);
    const flow = useReactFlow<BoardNode>();
    const toast = useToast();
    const entityMap = useMemo(
      () => new Map(entities.map((entity) => [entity.id, entity])),
      [entities],
    );
    const currentBoard = saveQueue.draft<Board>(key) || board;
    const externalState = (entry?.pending.state ??
      entry?.inflight?.changes.state ??
      currentBoard.state) as BoardState;
    const [nodes, setNodes] = useState<BoardNode[]>([]);
    const nodesRef = useRef<BoardNode[]>([]);
    const boardRef = useRef(currentBoard);
    const containerRef = useRef<HTMLDivElement>(null);
    const dragging = useRef(false);
    const ready = useRef(false);
    const selectionHash = useRef("");
    boardRef.current = currentBoard;
    const update = useCallback((next: BoardNode[]) => {
      nodesRef.current = next;
      setNodes(next);
    }, []);
    useLayoutEffect(() => {
      if (dragging.current) return;
      const selected = new Set(
        nodesRef.current.filter((node) => node.selected).map((node) => node.id),
      );
      const groups: GroupNode[] = externalState.groups.map((group) => ({
        id: "group:" + group.id,
        type: "group",
        position: { x: group.x, y: group.y },
        data: { group },
        width: group.width,
        height: group.height,
        style: { width: group.width, height: group.height },
        selected: selected.has("group:" + group.id),
        zIndex: -1,
      }));
      const cards: CardNode[] = externalState.placements
        .filter((placement) => entityMap.has(placement.entity_id))
        .map((placement) => ({
          id: placement.entity_id,
          type: "entity",
          position: { x: placement.x, y: placement.y },
          data: { entity: entityMap.get(placement.entity_id)! },
          parentId: placement.group_id
            ? "group:" + placement.group_id
            : undefined,
          selected: selected.has(placement.entity_id),
          dragHandle: ".entity-drag-handle",
          width: WIDTH,
          height: HEIGHT,
        }));
      update([...groups, ...cards]);
      ready.current = true;
    }, [board.id, externalState, entityMap, update]);
    useEffect(() => {
      update(
        nodesRef.current.map((node) => {
          if (node.type === "group") {
            const children = nodesRef.current.filter(
              (child) => child.parentId === node.id,
            );
            return {
              ...node,
              hidden:
                filter !== null &&
                !children.some((child) => filter.has(child.id)),
            };
          }
          const hidden = filter !== null && !filter.has(node.id);
          return {
            ...node,
            hidden,
            selected: hidden ? false : node.selected,
            data: { entity: entityMap.get(node.id) || node.data.entity },
          };
        }),
      );
    }, [filter, entityMap, update, externalState]);
    const serialize = useCallback((): BoardState => {
      const current = nodesRef.current;
      const groups = current
        .filter((node): node is GroupNode => node.type === "group")
        .map((node) => ({
          ...node.data.group,
          x: node.position.x,
          y: node.position.y,
          width:
            node.width || Number(node.style?.width) || node.data.group.width,
          height:
            node.height || Number(node.style?.height) || node.data.group.height,
        }));
      const groupIds = new Set(groups.map((group) => group.id));
      const preserved = boardRef.current.state.placements
        .filter((placement) => !entityMap.has(placement.entity_id))
        .map((placement) => {
          if (!placement.group_id || groupIds.has(placement.group_id))
            return placement;
          const old = boardRef.current.state.groups.find(
            (group) => group.id === placement.group_id,
          );
          return {
            ...placement,
            x: placement.x + (old?.x || 0),
            y: placement.y + (old?.y || 0),
            group_id: null,
          };
        });
      const placements = current
        .filter((node) => node.type === "entity")
        .map((node) => ({
          entity_id: node.id,
          x: node.position.x,
          y: node.position.y,
          group_id: node.parentId?.replace("group:", "") || null,
        }));
      return {
        groups,
        placements: [...placements, ...preserved],
        viewport: flow.getViewport(),
      };
    }, [entityMap, flow]);
    const persist = useCallback(() => {
      if (!ready.current) return;
      const state = serialize();
      if (JSON.stringify(state) !== JSON.stringify(boardRef.current.state))
        saveQueue.patch(key, { state });
    }, [serialize, key]);
    const delayedPersist = useCallback(() => {
      setTimeout(persist, 0);
    }, [persist]);
    const onChanges = useCallback(
      (changes: NodeChange<BoardNode>[]) => {
        update(applyNodeChanges(changes, nodesRef.current));
        if (
          changes.some(
            (change) => change.type === "position" && !change.dragging,
          )
        )
          delayedPersist();
      },
      [update, delayedPersist],
    );
    const focus = useCallback(
      (id: string) => {
        void flow.fitView({
          nodes: [{ id }],
          duration: 200,
          padding: 0.7,
          maxZoom: 1.1,
        });
      },
      [flow],
    );
    const place = useCallback(
      (id: string, point?: { x: number; y: number }) => {
        if (nodesRef.current.some((node) => node.id === id)) {
          focus(id);
          return;
        }
        const entity = entityMap.get(id);
        if (!entity) return;
        const rect = containerRef.current?.getBoundingClientRect();
        const screen = point || {
          x: (rect?.left || 0) + (rect?.width || 800) / 2,
          y: (rect?.top || 0) + (rect?.height || 600) / 2,
        };
        const position = flow.screenToFlowPosition(screen);
        update([
          ...nodesRef.current,
          {
            id,
            type: "entity",
            position: { x: position.x - WIDTH / 2, y: position.y - 35 },
            data: { entity },
            dragHandle: ".entity-drag-handle",
            width: WIDTH,
            height: HEIGHT,
          },
        ]);
        delayedPersist();
      },
      [entityMap, focus, flow, update, delayedPersist],
    );
    useImperativeHandle(
      ref,
      () => ({
        place,
        focus,
        fit: () => {
          void flow.fitView({ duration: 200, padding: 0.18, maxZoom: 1.2 });
        },
        remove: () => {
          update(
            nodesRef.current.filter(
              (node) => node.type === "group" || !node.selected,
            ),
          );
          delayedPersist();
        },
        group: (title) => {
          const selected = nodesRef.current.filter(
            (node) => node.type === "entity" && node.selected,
          );
          if (!selected.length) return;
          const groupId = uuid();
          const absolute = selected.map((node) => {
            const parent = nodesRef.current.find(
              (candidate) => candidate.id === node.parentId,
            );
            return {
              node,
              x: node.position.x + (parent?.position.x || 0),
              y: node.position.y + (parent?.position.y || 0),
            };
          });
          const left = Math.min(...absolute.map((item) => item.x)) - 25,
            top = Math.min(...absolute.map((item) => item.y)) - 50;
          const width =
            Math.max(...absolute.map((item) => item.x + WIDTH)) - left + 25;
          const height =
            Math.max(...absolute.map((item) => item.y + HEIGHT)) - top + 25;
          const group: BoardGroup = {
            id: groupId,
            title,
            x: left,
            y: top,
            width,
            height,
            color: "#34546a",
          };
          const updated = nodesRef.current.map((node) => {
            const found = absolute.find((item) => item.node.id === node.id);
            return found
              ? {
                  ...node,
                  parentId: "group:" + groupId,
                  position: { x: found.x - left, y: found.y - top },
                }
              : node;
          });
          update([
            {
              id: "group:" + groupId,
              type: "group",
              position: { x: left, y: top },
              data: { group },
              width,
              height,
              style: { width, height },
              zIndex: -1,
            },
            ...updated,
          ]);
          delayedPersist();
        },
        ungroup: () => {
          const selectedGroups = new Set(
            nodesRef.current
              .filter((node) => node.type === "group" && node.selected)
              .map((node) => node.id),
          );
          if (!selectedGroups.size)
            nodesRef.current
              .filter((node) => node.selected && node.parentId)
              .forEach((node) => selectedGroups.add(node.parentId!));
          const updated = nodesRef.current
            .filter((node) => !selectedGroups.has(node.id))
            .map((node) => {
              if (!node.parentId || !selectedGroups.has(node.parentId))
                return node;
              const parent = nodesRef.current.find(
                (candidate) => candidate.id === node.parentId,
              )!;
              return {
                ...node,
                parentId: undefined,
                position: {
                  x: node.position.x + parent.position.x,
                  y: node.position.y + parent.position.y,
                },
              };
            });
          update(updated);
          delayedPersist();
        },
        editGroup: (id, values) => {
          update(
            nodesRef.current.map((node) =>
              node.type === "group" && node.data.group.id === id
                ? {
                    ...node,
                    data: { group: { ...node.data.group, ...values } },
                  }
                : node,
            ),
          );
          delayedPersist();
        },
        arrange: () => {
          const current = nodesRef.current.map((node) => ({
            ...node,
            position: { ...node.position },
          }));
          const graph = new dagre.graphlib.Graph()
            .setDefaultEdgeLabel(() => ({}))
            .setGraph({ rankdir: "LR", nodesep: 65, ranksep: 105 });
          for (const parent of current.filter(
            (node) => node.type === "group",
          )) {
            const children = current.filter(
              (node) => node.parentId === parent.id,
            );
            const columns = Math.max(1, Math.ceil(Math.sqrt(children.length)));
            const width = columns * (WIDTH + 28) + 25,
              height =
                Math.ceil(children.length / columns) * (HEIGHT + 28) + 58;
            parent.width = width;
            parent.height = height;
            parent.style = { width, height };
            children.forEach((node, index) => {
              node.position = {
                x: 22 + (index % columns) * (WIDTH + 28),
                y: 50 + Math.floor(index / columns) * (HEIGHT + 28),
              };
            });
          }
          const topLevel = current.filter((node) => !node.parentId);
          topLevel.forEach((node) =>
            graph.setNode(node.id, {
              width: node.type === "group" ? node.width! : WIDTH,
              height: node.type === "group" ? node.height! : HEIGHT,
            }),
          );
          relations.forEach((relation) => {
            const source = current.find(
                (node) => node.id === relation.source_id,
              ),
              target = current.find((node) => node.id === relation.target_id);
            if (!source || !target) return;
            const from = source.parentId || source.id,
              to = target.parentId || target.id;
            if (from !== to) graph.setEdge(from, to);
          });
          dagre.layout(graph);
          topLevel.forEach((node) => {
            const position = graph.node(node.id);
            node.position = {
              x: position.x - position.width / 2,
              y: position.y - position.height / 2,
            };
          });
          update(current);
          delayedPersist();
          setTimeout(() => {
            void flow.fitView({ padding: 0.2, maxZoom: 1.05, duration: 250 });
          }, 50);
          toast("Disposition réorganisée");
        },
      }),
      [place, focus, flow, entityMap, update, delayedPersist, relations, toast],
    );
    const edges = useMemo<Edge[]>(() => {
      const ids = new Set(
        nodes
          .filter((node) => node.type === "entity" && !node.hidden)
          .map((node) => node.id),
      );
      return relations
        .filter(
          (relation) =>
            ids.has(relation.source_id) && ids.has(relation.target_id),
        )
        .map((relation) => ({
          id: relation.id,
          source: relation.source_id,
          target: relation.target_id,
          label: relation.type,
          type: "default",
          markerEnd: relation.directed
            ? { type: MarkerType.ArrowClosed, width: 15, height: 15 }
            : undefined,
          style: {
            stroke:
              relation.status === "verified"
                ? "#579a88"
                : relation.status === "hypothesis"
                  ? "#937f5f"
                  : "#576e8d",
            strokeWidth: 1.4,
          },
          labelStyle: { fill: "#b8c7da", fontSize: 10 },
          labelBgStyle: { fill: "#101923", fillOpacity: 0.95 },
          labelBgPadding: [7, 4] as [number, number],
          labelBgBorderRadius: 4,
        }));
    }, [relations, nodes]);
    return (
      <CardActions.Provider value={onOpen}>
        <PersistContext.Provider value={delayedPersist}>
          <div
            className="board-canvas"
            ref={containerRef}
            onDragOver={(event) => {
              if (event.dataTransfer.types.includes("application/oib-entity")) {
                event.preventDefault();
                event.dataTransfer.dropEffect = "copy";
              }
            }}
            onDrop={(event) => {
              const id = event.dataTransfer.getData("application/oib-entity");
              if (id) {
                event.preventDefault();
                place(id, { x: event.clientX, y: event.clientY });
              }
            }}
          >
            <ReactFlow<BoardNode>
              key={board.id}
              nodes={nodes}
              edges={edges}
              nodeTypes={nodeTypes}
              onNodesChange={onChanges}
              defaultViewport={externalState.viewport}
              onMoveEnd={delayedPersist}
              onNodeDragStart={() => {
                dragging.current = true;
              }}
              onNodeDragStop={() => {
                dragging.current = false;
                delayedPersist();
              }}
              onNodeClick={(event, node) => {
                if (
                  node.type === "entity" &&
                  !event.shiftKey &&
                  !event.ctrlKey &&
                  !event.metaKey
                )
                  onOpen(node.id);
              }}
              onNodeDoubleClick={(_event, node) => {
                if (node.type === "group") onEditGroup(node.data.group);
              }}
              onEdgeClick={(_event, edge) => {
                const relation = relations.find((item) => item.id === edge.id);
                if (relation) onRelation(relation);
              }}
              onConnect={(connection: Connection) => {
                if (connection.source && connection.target)
                  onConnect(connection.source, connection.target);
              }}
              onSelectionChange={({ nodes: selected }) => {
                const ids = selected.map((node) => node.id).sort();
                const hash = ids.join(",");
                if (hash !== selectionHash.current) {
                  selectionHash.current = hash;
                  onSelection(ids);
                }
              }}
              minZoom={0.08}
              maxZoom={3}
              panOnDrag={tool === "pan" ? [0, 1, 2] : [1, 2]}
              selectionOnDrag={tool === "select"}
              selectionKeyCode="Shift"
              multiSelectionKeyCode={["Control", "Meta", "Shift"]}
              deleteKeyCode={null}
              nodeDragThreshold={6}
              zoomOnPinch
              panOnScroll={false}
              colorMode="dark"
              onlyRenderVisibleElements
              proOptions={{ hideAttribution: true }}
            >
              <Background gap={25} size={1} color="#28384a" />
              <Controls showInteractive={false} />
              <MiniMap
                nodeColor={(node) =>
                  node.type === "entity"
                    ? entityColors[
                        (node.data as { entity: EntitySummary }).entity.type
                      ]
                    : "#263749"
                }
                maskColor="#0b1018bb"
                pannable
                zoomable
              />
            </ReactFlow>
            {!nodes.some((node) => node.type === "entity") && (
              <div className="canvas-empty">
                <h2>Votre tableau d’enquête</h2>
                <p>
                  Glissez des fiches depuis la bibliothèque pour construire
                  cette vue.
                </p>
              </div>
            )}
          </div>
        </PersistContext.Provider>
      </CardActions.Provider>
    );
  },
);
