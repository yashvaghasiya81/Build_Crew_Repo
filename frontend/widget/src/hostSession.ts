// Host session (spec 007 FR-011 – FR-015): a host page that already signed the employee in
// hands its token to the chatbot, so there's no second login. The token lives only in this
// module variable and React state, never in browser storage or the DOM (spec 005 FR-017).

export type HostSession = {
  token: string;
  email: string;
  /** Called when the API rejects the token (401), so the host signs out too. */
  onSignedOut?: () => void;
};

let current: HostSession | null = null;
const listeners = new Set<() => void>();

function notify() {
  listeners.forEach((fn) => fn());
}

export const hostSession = {
  get: (): HostSession | null => current,
  subscribe(fn: () => void): () => void {
    listeners.add(fn);
    return () => listeners.delete(fn);
  },
  set(s: HostSession): void {
    if (!s || typeof s.token !== "string" || !s.token || typeof s.email !== "string") {
      throw new TypeError("setSession needs { token, email }");
    }
    current = { token: s.token, email: s.email, onSignedOut: s.onSignedOut };
    notify();
  },
  clear(): void {
    if (current === null) return;
    current = null;
    notify();
  },
  /** The API said the token is no longer valid: clear it and tell the host. */
  expired(): void {
    const s = current;
    hostSession.clear();
    s?.onSignedOut?.();
  },
};
