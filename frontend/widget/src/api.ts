// Calls to the Build_Crew API (spec 003). The token is passed in by the caller and is
// never stored here or in browser storage (FR-048).

let API_URL: string = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

/** Set by the embed script from its `data-api-url` attribute. */
export function setApiUrl(url: string): void {
  API_URL = url.replace(/\/+$/, "");
}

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
  method: "GET" | "POST" | "PATCH" | "DELETE",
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

export async function login(email: string, password: string): Promise<string> {
  let res: Response;
  try {
    res = await post("/auth/login", { email, password });
  } catch (err) {
    if (err instanceof Unauthorized) throw new LoginRefused();
    throw new ServiceUnavailable(); // network failure, CORS refusal, server down
  }
  if (res.status >= 500) throw new ServiceUnavailable();
  if (!res.ok) throw new LoginRefused();
  const data: { access_token: string } = await res.json();
  return data.access_token;
}

export async function logout(token: string): Promise<void> {
  try {
    await post("/auth/logout", undefined, token);
  } catch {
    // Already invalid: nothing more to revoke.
  }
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
