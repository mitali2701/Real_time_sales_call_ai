/**
 * Strictly in-memory CSRF token holder.
 * Security contract: never persist tokens or session credentials to localStorage/sessionStorage.
 */

let inMemoryCsrfToken: string | null = null;
const listeners = new Set<() => void>();

export function getCsrfToken(): string | null {
  return inMemoryCsrfToken;
}

export function setCsrfToken(token: string | null): void {
  const normalized = token && token.trim().length > 0 ? token.trim() : null;
  if (inMemoryCsrfToken === normalized) {
    return;
  }
  inMemoryCsrfToken = normalized;
  for (const listener of listeners) {
    listener();
  }
}

export function clearCsrfToken(): void {
  setCsrfToken(null);
}

export function subscribeCsrfToken(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
