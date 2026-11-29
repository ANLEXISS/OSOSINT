import { gcm } from "@noble/ciphers/aes.js";

let draftKey: Uint8Array | undefined;
const prefix = "oib2.";
const encoder = new TextEncoder();

function decode(value: string): Uint8Array {
  return Uint8Array.from(atob(value), (char) => char.charCodeAt(0));
}
function encode(value: Uint8Array): string {
  let text = "";
  for (let offset = 0; offset < value.length; offset += 32768) {
    text += String.fromCharCode(...value.subarray(offset, offset + 32768));
  }
  return btoa(text);
}
export function setDraftKey(value: string): void {
  clearDraftKey();
  draftKey = decode(value);
  if (draftKey.length !== 32) throw new Error("Clé de brouillon invalide");
  // Convert existing drafts on this browser after a successful unlock.
  for (const name of Object.keys(localStorage)) {
    if (name.startsWith("oib.pending.") || name.startsWith("oib.comment.")) {
      try {
        readStored(name, null);
      } catch {
        const existing = localStorage.getItem(name);
        if (existing !== null && !existing.startsWith(prefix)) {
          writeStored(name, { unparsed_legacy: existing });
        }
      }
    }
  }
}
export function clearDraftKey(): void {
  draftKey?.fill(0);
  draftKey = undefined;
}
export function writeStored(name: string, value: unknown): void {
  if (!draftKey) throw new Error("Coffre verrouillé");
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  const ciphertext = gcm(draftKey, nonce, encoder.encode(name)).encrypt(
    encoder.encode(JSON.stringify(value)),
  );
  const stored = new Uint8Array(nonce.length + ciphertext.length);
  stored.set(nonce);
  stored.set(ciphertext, nonce.length);
  localStorage.setItem(name, prefix + encode(stored));
}
export function readStored<T>(name: string, fallback: T): T {
  const stored = localStorage.getItem(name);
  if (stored === null) return fallback;
  if (!draftKey) throw new Error("Coffre verrouillé");
  if (!stored.startsWith(prefix)) {
    const legacy = JSON.parse(stored) as T;
    writeStored(name, legacy);
    return legacy;
  }
  const bytes = decode(stored.slice(prefix.length));
  const plaintext = gcm(
    draftKey,
    bytes.subarray(0, 12),
    encoder.encode(name),
  ).decrypt(bytes.subarray(12));
  return JSON.parse(new TextDecoder().decode(plaintext)) as T;
}
