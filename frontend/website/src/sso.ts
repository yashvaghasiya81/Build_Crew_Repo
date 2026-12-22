// Single sign-on (spec 016). The sign-in itself runs in a popup on the gateway's origin
// (/sso/login.html, OIDC Authorization Code + PKCE); this file only opens it and waits for the app
// token it posts back. The token is returned to the caller and kept in React state only.
// This file is IDENTICAL in frontend/website/src and frontend/widget/src: edit both together.

export const SSO_TEXT = {
  company: "Company",
  companyHint: "Your company's sign-in name, e.g. cubegle",
  signInSso: "Sign in with SSO",
  waiting: "Finish signing in in the window that opened…",
  popupBlocked: "Your browser blocked the sign-in window. Allow pop-ups for this site and try again.",
  failed: "Sign-in didn't complete. Try again.",
  or: "or use your password",
  usePassword: "Use your password instead",
};

export type SsoResult = { token: string; email: string };

const SLUG = /^[a-z0-9-]{2,40}$/;

export function validCompany(value: string): boolean {
  return SLUG.test(value.trim().toLowerCase());
}

/**
 * Opens the sign-in popup and resolves with the app token. Must be called from a click handler
 * (browsers block popups opened later). `ssoOrigin` is where /sso/login.html is served (the
 * gateway); messages from any other origin or window are ignored.
 */
export function signInWithSso(company: string, ssoOrigin: string): Promise<SsoResult> {
  const tenant = company.trim().toLowerCase();
  const url =
    `${ssoOrigin}/sso/login.html?tenant=${encodeURIComponent(tenant)}` +
    `&origin=${encodeURIComponent(window.location.origin)}`;
  const popup = window.open(url, "build-crew-sso", "width=480,height=640");
  if (!popup) return Promise.reject(new Error(SSO_TEXT.popupBlocked));
  return new Promise((resolve, reject) => {
    const done = (fn: () => void) => {
      window.removeEventListener("message", onMessage);
      window.clearInterval(timer);
      fn();
    };
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== ssoOrigin || event.source !== popup) return;
      const data = event.data as { type?: string; access_token?: string; email?: string };
      if (data?.type === "build-crew-sso" && typeof data.access_token === "string") {
        done(() => resolve({ token: data.access_token as string, email: data.email ?? "" }));
      } else if (data?.type === "build-crew-sso-error") {
        done(() => reject(new Error(SSO_TEXT.failed)));
      }
    };
    window.addEventListener("message", onMessage);
    // The user closed the popup without finishing.
    const timer = window.setInterval(() => {
      if (popup.closed) done(() => reject(new Error(SSO_TEXT.failed)));
    }, 500);
  });
}
