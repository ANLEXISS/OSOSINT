export type EntityType =
  | "person"
  | "organization"
  | "place"
  | "identity"
  | "infrastructure"
  | "document"
  | "event"
  | "note";
export type Priority = "low" | "normal" | "high" | "critical";
export interface Property {
  id: string;
  label: string;
  value: string;
}
export interface ImportantDate {
  id: string;
  label: string;
  value: string;
}
export interface Task {
  id: string;
  text: string;
  done: boolean;
  due: string | null;
}
export interface Checklist {
  id: string;
  title: string;
  items: Task[];
}
export interface Source {
  id: string;
  label: string;
  url: string | null;
  document_id: string | null;
  observed_at: string | null;
  source_type: string;
  external_id: string | null;
  confidence: number | null;
}
export interface EntitySummary {
  id: string;
  investigation_id: string;
  type: EntityType;
  title: string;
  summary: string;
  status: string;
  priority: Priority;
  confidence: number | null;
  tags: string[];
  deleted_at: string | null;
  version: number;
  created_at: string;
  updated_at: string;
  document_count: number;
  comment_count: number;
  task_count: number;
  completed_tasks: number;
}
export interface EntityDetail extends EntitySummary {
  description: string;
  properties: Property[];
  dates: ImportantDate[];
  checklists: Checklist[];
  notes: string;
  provenance: Source[];
}
export interface Investigation {
  id: string;
  title: string;
  description: string;
  category: string;
  tags: string[];
  archived: boolean;
  deleted_at: string | null;
  version: number;
  created_at: string;
  updated_at: string;
  entity_count?: number;
  document_count?: number;
  board_count?: number;
  board_id?: string;
}
export interface Placement {
  entity_id: string;
  x: number;
  y: number;
  group_id: string | null;
}
export interface BoardGroup {
  id: string;
  title: string;
  x: number;
  y: number;
  width: number;
  height: number;
  color: string;
}
export interface Viewport {
  x: number;
  y: number;
  zoom: number;
}
export interface BoardState {
  placements: Placement[];
  groups: BoardGroup[];
  viewport: Viewport;
}
export interface Board {
  id: string;
  investigation_id: string;
  title: string;
  state: BoardState;
  version: number;
  deleted_at: string | null;
  created_at: string;
  updated_at: string;
}
export interface Relation {
  id: string;
  investigation_id: string;
  source_id: string;
  target_id: string;
  type: string;
  description: string;
  confidence: number | null;
  status: "hypothesis" | "reported" | "verified";
  directed: boolean;
  sources: Source[];
  valid_from: string | null;
  valid_to: string | null;
  deleted_at: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}
export interface DocumentRecord {
  id: string;
  investigation_id: string;
  entity_id: string | null;
  kind: "file" | "link";
  filename: string;
  media_type: string;
  size: number;
  sha256: string | null;
  url: string | null;
  caption: string;
  metadata: {
    preview: string;
    width?: number;
    height?: number;
    format?: string;
    preview_reason?: string;
    submitted_media_type?: string;
  };
  upload_key: string | null;
  deleted_at: string | null;
  version: number;
  created_at: string;
}
export interface Comment {
  id: string;
  investigation_id: string;
  entity_id: string | null;
  document_id: string | null;
  author: string;
  kind: "note" | "observation" | "hypothesis" | "conclusion";
  body: string;
  mentions: string[];
  created_at: string;
}
export interface Activity {
  id: number;
  investigation_id: string;
  entity_id: string | null;
  target_id: string | null;
  action: string;
  author: string;
  detail: Record<string, unknown>;
  created_at: string;
}
export interface Session {
  draft_key: string;
  name: string;
  csrf: string;
  upload_limit: number;
}
export interface SearchResult {
  entity_id: string;
  title: string;
  snippet: string;
}
export type ResourceKind =
  | "case"
  | "entity"
  | "board"
  | "relation"
  | "document";
export type Resource =
  | Investigation
  | EntityDetail
  | Board
  | Relation
  | DocumentRecord;
export const entityLabels: Record<EntityType, string> = {
  person: "Personne",
  organization: "Organisation",
  place: "Lieu",
  identity: "Identité numérique",
  infrastructure: "Infrastructure",
  document: "Document",
  event: "Événement",
  note: "Note",
};
export const entityColors: Record<EntityType, string> = {
  person: "#71c9d9",
  organization: "#81a9ee",
  place: "#9bcf9a",
  identity: "#ba9de6",
  infrastructure: "#69d2bc",
  document: "#a5b5ca",
  event: "#e2b978",
  note: "#c2b9a8",
};
export const priorityLabels: Record<Priority, string> = {
  low: "Faible",
  normal: "Normale",
  high: "Haute",
  critical: "Critique",
};
export const relationStatusLabels = {
  hypothesis: "Hypothèse",
  reported: "Rapporté",
  verified: "Vérifié",
};
export const commentLabels = {
  note: "Note",
  observation: "Observation",
  hypothesis: "Hypothèse",
  conclusion: "Conclusion vérifiée",
};
export function uuid(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const value = Array.from(bytes, (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
  return (
    value.slice(0, 8) +
    "-" +
    value.slice(8, 12) +
    "-" +
    value.slice(12, 16) +
    "-" +
    value.slice(16, 20) +
    "-" +
    value.slice(20)
  );
}
export const newSource = (): Source => ({
  id: uuid(),
  label: "",
  url: null,
  document_id: null,
  observed_at: null,
  source_type: "manual",
  external_id: null,
  confidence: null,
});
export const displayDate = (date?: string | null): string =>
  date
    ? new Date(date).toLocaleString("fr-FR", {
        dateStyle: "medium",
        timeStyle: "short",
      })
    : "—";
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} o`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} Kio`;
  return `${(bytes / 1024 / 1024).toFixed(1)} Mio`;
}
