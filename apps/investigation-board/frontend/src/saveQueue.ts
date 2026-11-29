import { useEffect, useState } from "react";
import { readStored, writeStored } from "./browserCrypto";
import { api, ApiError, clearSession } from "./api";
import { uuid, type Resource, type ResourceKind } from "./types";

type Fields = Record<string, unknown>;
interface Inflight {
  id: string;
  changes: Fields;
}
export interface SaveEntry {
  key: string;
  kind: ResourceKind;
  id: string;
  caseId: string;
  server?: Resource;
  version: number;
  pending: Fields;
  inflight?: Inflight;
  busy: boolean;
  error?: string;
  conflict?: Resource;
  savedAt?: number;
  localError?: boolean;
}
const paths: Record<ResourceKind, string> = {
  case: "/cases/",
  entity: "/entities/",
  board: "/boards/",
  relation: "/relations/",
  document: "/documents/",
};
const prefix = "oib.pending.v1.";

class SaveQueue {
  private entries = new Map<string, SaveEntry>();
  private timers = new Map<string, ReturnType<typeof setTimeout>>();
  private listeners = new Map<string, Set<() => void>>();
  private savedListeners = new Set<
    (kind: ResourceKind, resource: Resource) => void
  >();
  private active = false;
  private running = new Map<string, Promise<void>>();

  constructor() {
    window.addEventListener("online", () => {
      void this.flushAll();
    });
    window.addEventListener("pagehide", () => {
      void this.flushAll();
    });
    window.addEventListener("beforeunload", (event) => {
      if (this.pendingCount() > 0) {
        event.preventDefault();
        event.returnValue = "";
      }
    });
  }

  subscribe(key: string, listener: () => void): () => void {
    if (!this.listeners.has(key)) this.listeners.set(key, new Set());
    this.listeners.get(key)!.add(listener);
    return () => {
      this.listeners.get(key)?.delete(listener);
    };
  }
  onSaved(
    listener: (kind: ResourceKind, resource: Resource) => void,
  ): () => void {
    this.savedListeners.add(listener);
    return () => {
      this.savedListeners.delete(listener);
    };
  }
  private publish(entry: SaveEntry): void {
    this.listeners.get(entry.key)?.forEach((listener) => listener());
    this.listeners.get("*")?.forEach((listener) => listener());
  }
  private persist(entry: SaveEntry): void {
    try {
      if (!entry.inflight && Object.keys(entry.pending).length === 0)
        localStorage.removeItem(prefix + entry.key);
      else
        writeStored(prefix + entry.key, {
          key: entry.key,
          kind: entry.kind,
          id: entry.id,
          caseId: entry.caseId,
          version: entry.version,
          pending: entry.pending,
          inflight: entry.inflight,
        });
      entry.localError = false;
    } catch {
      entry.localError = true;
    }
  }
  seed(kind: ResourceKind, resource: Resource, caseId: string): string {
    const key = kind + ":" + resource.id;
    let entry = this.entries.get(key);
    if (!entry) {
      entry = {
        key,
        kind,
        id: resource.id,
        caseId,
        server: resource,
        version: resource.version,
        pending: {},
        busy: false,
      };
      this.entries.set(key, entry);
    } else {
      entry.server = resource;
      if (!entry.inflight && Object.keys(entry.pending).length === 0)
        entry.version = resource.version;
    }
    this.publish(entry);
    return key;
  }
  entry(key: string): SaveEntry | undefined {
    return this.entries.get(key);
  }
  draft<T>(key: string): T | undefined {
    const entry = this.entries.get(key);
    if (!entry?.server) return undefined;
    return {
      ...entry.server,
      ...entry.inflight?.changes,
      ...entry.pending,
    } as T;
  }
  patch(key: string, changes: Fields): void {
    const entry = this.entries.get(key);
    if (!entry) throw new Error("Élément non chargé");
    entry.pending = { ...entry.pending, ...structuredClone(changes) };
    if (!entry.conflict) entry.error = undefined;
    this.persist(entry);
    this.publish(entry);
    if (this.timers.has(key)) clearTimeout(this.timers.get(key));
    this.timers.set(
      key,
      setTimeout(() => {
        void this.flush(key);
      }, 450),
    );
  }
  async start(): Promise<void> {
    for (let index = 0; index < localStorage.length; index++) {
      const storageKey = localStorage.key(index)!;
      if (!storageKey.startsWith(prefix)) continue;
      try {
        const entry = readStored<SaveEntry | null>(storageKey, null);
        if (!entry) continue;
        if (
          !Object.hasOwn(paths, entry.kind) ||
          !/^[0-9a-f-]{36}$/i.test(entry.id)
        )
          continue;
        this.entries.set(entry.key, {
          ...entry,
          busy: false,
          error: undefined,
        });
      } catch {
        /* A corrupt local copy is retained for manual recovery. */
      }
    }
    this.active = true;
    for (const entry of this.entries.values()) {
      if (
        !entry.server &&
        (entry.inflight || Object.keys(entry.pending).length)
      ) {
        try {
          const resource = await api<Resource>(paths[entry.kind] + entry.id);
          this.seed(entry.kind, resource, entry.caseId);
        } catch (error) {
          entry.error =
            error instanceof Error ? error.message : "Copie locale en attente";
          this.publish(entry);
        }
      }
    }
    await this.flushAll();
  }
  pause(): void {
    this.active = false;
    this.entries.clear();
    clearSession();
  }
  flush(key: string): Promise<void> {
    const existing = this.running.get(key);
    if (existing) return existing;
    const operation = this.flushEntry(key);
    this.running.set(key, operation);
    void operation.finally(() => this.running.delete(key));
    return operation;
  }
  private async flushEntry(key: string): Promise<void> {
    const entry = this.entries.get(key);
    if (!this.active || !entry?.server || entry.busy || entry.conflict) return;
    clearTimeout(this.timers.get(key));
    if (!entry.inflight && Object.keys(entry.pending).length === 0) return;
    if (!entry.inflight) {
      entry.inflight = { id: uuid(), changes: entry.pending };
      entry.pending = {};
    }
    entry.busy = true;
    entry.error = undefined;
    this.persist(entry);
    this.publish(entry);
    const changes = entry.inflight.changes;
    const body =
      entry.kind === "board"
        ? {
            mutation_id: entry.inflight.id,
            expected_version: entry.version,
            state:
              changes.state ??
              ("state" in entry.server ? entry.server.state : undefined),
            title:
              changes.title ??
              ("title" in entry.server ? entry.server.title : undefined),
          }
        : {
            mutation_id: entry.inflight.id,
            expected_version: entry.version,
            changes,
          };
    const serialized = JSON.stringify(body);
    let retry = false;
    try {
      const resource = await api<Resource>(paths[entry.kind] + entry.id, {
        method: entry.kind === "board" ? "PUT" : "PATCH",
        body: serialized,
        keepalive: new TextEncoder().encode(serialized).length < 60000,
      });
      entry.server = resource;
      entry.version = resource.version;
      entry.inflight = undefined;
      entry.savedAt = Date.now();
      this.savedListeners.forEach((listener) => listener(entry.kind, resource));
    } catch (error) {
      entry.error =
        error instanceof Error ? error.message : "Connexion interrompue";
      if (error instanceof ApiError && error.status === 409) {
        const detail = error.detail as { current?: Resource };
        entry.conflict = detail.current;
      } else if (error instanceof ApiError && error.status === 422) {
        entry.pending = { ...entry.inflight?.changes, ...entry.pending };
        entry.inflight = undefined;
      } else if (!(error instanceof ApiError) || error.status >= 500)
        retry = true;
    } finally {
      entry.busy = false;
      this.persist(entry);
      this.publish(entry);
    }
    if (!entry.error && Object.keys(entry.pending).length)
      await this.flushEntry(key);
    else if (retry && this.active)
      this.timers.set(
        key,
        setTimeout(() => {
          void this.flush(key);
        }, 5000),
      );
  }
  async flushAll(): Promise<void> {
    await Promise.all(
      Array.from(this.entries.keys()).map((key) => this.flush(key)),
    );
  }
  pendingCount(): number {
    return Array.from(this.entries.values()).filter(
      (entry) => entry.inflight || Object.keys(entry.pending).length,
    ).length;
  }
  errors(): SaveEntry[] {
    return Array.from(this.entries.values()).filter(
      (entry) => entry.error || entry.localError,
    );
  }
  resolve(key: string, keepLocal: boolean): void {
    const entry = this.entries.get(key);
    if (!entry?.conflict) return;
    const current = entry.conflict;
    const changes = { ...entry.inflight?.changes, ...entry.pending };
    entry.server = current;
    entry.version = current.version;
    entry.inflight = undefined;
    entry.pending = keepLocal ? changes : {};
    entry.conflict = undefined;
    entry.error = undefined;
    this.persist(entry);
    this.publish(entry);
    if (keepLocal) void this.flush(key);
    else
      this.savedListeners.forEach((listener) => listener(entry.kind, current));
  }
}

export const saveQueue = new SaveQueue();
export function useSaveEntry(key: string | undefined): SaveEntry | undefined {
  const [, update] = useState(0);
  useEffect(
    () =>
      key
        ? saveQueue.subscribe(key, () => update((value) => value + 1))
        : undefined,
    [key],
  );
  return key ? saveQueue.entry(key) : undefined;
}
export function useSaveStatus(): { pending: number; errors: SaveEntry[] } {
  const [, update] = useState(0);
  useEffect(
    () => saveQueue.subscribe("*", () => update((value) => value + 1)),
    [],
  );
  return { pending: saveQueue.pendingCount(), errors: saveQueue.errors() };
}
