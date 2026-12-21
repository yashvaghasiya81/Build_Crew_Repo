// Cubegle Assistant name, wording and small helpers (spec 011, renamed by spec 012). This file is IDENTICAL in
// frontend/website/src and frontend/widget/src: edit both together.

export const PRODUCT_NAME = "Cubegle Assistant";

/** Example questions on the empty chat screen; a click asks them. */
export const EXAMPLE_QUESTIONS = [
  "What is our leave policy?",
  "How many leave days do I have left?",
  "What does the travel policy cover?",
];

export const TEXT = {
  welcome: "Welcome back",
  signInHint: "Sign in with your work email to ask the assistant.",
  email: "Work email",
  password: "Password",
  signIn: "Sign in",
  signingIn: "Signing in…",
  loginRefused: "That email and password don't match. Check both and try again.",
  unreachable: "The assistant can't be reached right now. Try again in a moment.",
  sessionEnded: "Your session ended. Sign in again to continue.",
  askPlaceholder: "Ask a question…",
  askLabel: "Your question",
  send: "Send",
  newChat: "New chat",
  logOut: "Log out",
  tryAgain: "Try again",
  copy: "Copy",
  copied: "Copied",
  typing: "Cubegle Assistant is writing an answer",
  sources: (n: number) => `Sources (${n})`,
  hideSources: "Hide sources",
  emptyIntro: "Ask about company policies or your own records. Answers show where they come from.",
  keyHint: "Enter to send, Shift+Enter for a new line",
};

/** Tag shown on a citation: data-table rows are the employee's own records. */
export function sourceLabel(kind: string | undefined): string {
  return kind === "table" ? "Your records" : "Policy document";
}

/** "alice.smith@x.com" → "Alice"; anything with digits or no letters → null (use "Hi there"). */
export function greetingName(email: string): string | null {
  const first = email.split("@")[0]?.split(/[._-]/)[0] ?? "";
  if (!/^[a-z]+$/i.test(first)) return null;
  return first.charAt(0).toUpperCase() + first.slice(1).toLowerCase();
}

export function greeting(email: string): string {
  const name = greetingName(email);
  return name ? `Hi ${name}, how can I help?` : "Hi there, how can I help?";
}
