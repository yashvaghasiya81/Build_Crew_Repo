// Calls to the Build_Crew API (spec 003). The token is passed in by the caller and is
// never stored here or in browser storage (FR-048).

export const API_URL: string = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export class Unauthorized extends Error {}
/** Sign-in refused: wrong email or password. */
export class LoginRefused extends Error {}
/** The API could not be reached or failed (network error or 5xx). */
export class ServiceUnavailable extends Error {}

export type Citation = { document_title: string; excerpt: string; kind?: "document" | "table" };

export type ChatResponse = {
  kind: "answer" | "follow_up" | "no_answer" | "refused" | "withheld";
  answer: string;
  citations: Citation[];
  route: string;
  follow_up: boolean;
  note: string | null;
};

/** One API call. A 401 always throws `Unauthorized`; other statuses are left to the caller. */
export async function request(
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
  token?: string,
): Promise<Response> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`${API_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401) throw new Unauthorized();
  return res;
}

function post(path: string, body: unknown, token?: string): Promise<Response> {
  return request("POST", path, body, token);
}

export async function login(email: string, password: string, tenant?: string): Promise<string> {
  let res: Response;
  try {
    res = await post("/auth/login", tenant ? { email, password, tenant } : { email, password });
  } catch (err) {
    if (err instanceof Unauthorized) throw new LoginRefused();
    throw new ServiceUnavailable(); // network failure, CORS refusal, server down
  }
  if (res.status >= 500) throw new ServiceUnavailable();
  if (!res.ok) throw new LoginRefused();
  const data: { access_token: string } = await res.json();
  return data.access_token;
}

/** Where the SSO sign-in page lives: the gateway origin the API is served from (spec 016). */
export const SSO_ORIGIN: string = new URL(API_URL, window.location.href).origin;

export type AuthConfig = { password_login: boolean; sso: boolean };

/** Which sign-in methods are on. If the API can't say, offer both (the server still decides). */
export async function authConfig(): Promise<AuthConfig> {
  try {
    const res = await request("GET", "/auth/config");
    if (res.ok) return res.json();
  } catch {
    // fall through
  }
  return { password_login: true, sso: true };
}

export async function logout(token: string): Promise<void> {
  try {
    await post("/auth/logout", undefined, token);
  } catch {
    // Already invalid: nothing more to revoke.
  }
}

export type TelegramLink = { telegram_link: string | null; expires_in: number };

// A one-time link that opens the Telegram bot with the code already attached (spec 006 FR-018).
export async function connectTelegram(token: string): Promise<TelegramLink> {
  const res = await post("/auth/link-code", undefined, token);
  if (!res.ok) throw new Error("Could not create a Telegram link. Please try again.");
  return res.json();
}

/** Example questions for the empty chat, from this company's documents (spec 013 FR-013).
 * They are optional: on any failure but an ended session there are simply none. */
export async function suggestions(token: string): Promise<string[]> {
  try {
    const res = await request("GET", "/suggestions", undefined, token);
    return res.ok ? await res.json() : [];
  } catch (err) {
    if (err instanceof Unauthorized) throw err;
    return [];
  }
}

export async function chat(token: string, question: string, sessionId: string): Promise<ChatResponse> {
  // save_history: this chat is kept in the user's chat history (spec 014). Telegram never sends it.
  const res = await post("/chat", { question, session_id: sessionId, save_history: true }, token);
  if (!res.ok) {
    const data: { detail?: string } = await res.json().catch(() => ({}));
    throw new Error(data.detail ?? "Something went wrong. Please try again later.");
  }
  return res.json();
}

export type Me = { id: string; email: string; role: "admin" | "member"; tenant_id: string };

/** Who is signed in, with the role the server loaded from the database (spec 017). */
export async function me(token: string): Promise<Me> {
  const res = await request("GET", "/auth/me", undefined, token);
  if (!res.ok) throw new ServiceUnavailable();
  return res.json();
}
