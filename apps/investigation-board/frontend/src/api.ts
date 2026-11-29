import { useRef } from "react";
import { uuid, type Session } from "./types";

import { setDraftKey, clearDraftKey } from "./browserCrypto";

let csrf = "";
const authListeners = new Set<() => void>();
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public detail: unknown,
  ) {
    super(message);
  }
}
export function setSession(session: Session): void {
  setDraftKey(session.draft_key);
  csrf = session.csrf;
}
export function clearSession(): void {
  csrf = "";
  clearDraftKey();
}
export function csrfToken(): string {
  return csrf;
}
export function onAuthenticationExpired(listener: () => void): () => void {
  authListeners.add(listener);
  return () => {
    authListeners.delete(listener);
  };
}
export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData))
    headers.set("Content-Type", "application/json");
  if (options.method && !["GET", "HEAD"].includes(options.method))
    headers.set("X-CSRF-Token", csrf);
  const response = await fetch("/api/v1" + path, {
    ...options,
    headers,
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!response.ok) {
    const body = await response
      .json()
      .catch(() => ({ detail: "Réponse du serveur indisponible" }));
    if (response.status === 401 && path !== "/login")
      authListeners.forEach((listener) => listener());
    const detail = body.detail;
    const message =
      typeof detail === "string"
        ? detail
        : detail?.message || "La modification a été refusée";
    throw new ApiError(response.status, message, detail);
  }
  return response.json() as Promise<T>;
}
export function mutation<T>(
  path: string,
  body: object,
  method = "POST",
): Promise<T> {
  return api<T>(path, { method, body: JSON.stringify(body) });
}

export function useMutationId(): (body: object) => string {
  const previous = useRef({ signature: "", id: "" });
  return (body) => {
    const signature = JSON.stringify(body);
    if (signature !== previous.current.signature)
      previous.current = { signature, id: uuid() };
    return previous.current.id;
  };
}
