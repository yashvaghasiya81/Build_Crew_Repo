// Entry point: adds the chat widget to any web page with one script tag.
//
//   <script src="https://…/widget.js" data-build-crew-widget
//           data-api-url="https://api.example.com" data-title="Cubegle Assistant"
//           data-primary-color="#2457c5"></script>
//
// Host mode (spec 012): a site that already signs the employee in adds `data-host-session`
// and hands its sign-in over, so the chatbot never shows its own login:
//
//   window.BuildCrewWidget.setSession({ token, email, onSignedOut })  // after the host's sign-in
//   window.BuildCrewWidget.clearSession()                             // on the host's log out
//
// In host mode the chat button only shows while a session is set; a 401 clears it and calls
// onSignedOut. The token is kept in memory only.
//
// The widget renders inside a Shadow DOM, so the host page's CSS can't change it and its CSS
// can't leak into the page. The host page's origin must be the API's WIDGET_ORIGIN (CORS).

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { ErrorBoundary } from "./ErrorBoundary";
import { setApiUrl } from "./api";
import { type HostSession, hostSession } from "./hostSession";
import { PRODUCT_NAME } from "./brand";
import tokens from "./tokens.css?inline";
import css from "./styles.css?inline";
import historyCss from "./history.css?inline";
import folioCss from "./folio.css?inline";

// currentScript is only set while a classic script first runs; a module script (vite dev) has
// none, so fall back to the marker attribute.
const script =
  (document.currentScript as HTMLScriptElement | null) ??
  document.querySelector<HTMLScriptElement>("script[data-build-crew-widget]");

declare global {
  interface Window {
    BuildCrewWidget?: { setSession: (s: HostSession) => void; clearSession: () => void };
  }
}

// Defined as soon as the script runs, so a host can call it before the widget has mounted.
window.BuildCrewWidget = { setSession: hostSession.set, clearSession: hostSession.clear };

function mount() {
  if (document.getElementById("build-crew-widget")) return; // included twice
  const config = script?.dataset ?? {};
  if (config.apiUrl) setApiUrl(config.apiUrl);

  const host = document.createElement("div");
  host.id = "build-crew-widget";
  if (config.primaryColor && CSS.supports("color", config.primaryColor)) {
    host.style.setProperty("--c-primary", config.primaryColor);
  }
  document.body.appendChild(host);

  const shadow = host.attachShadow({ mode: "open" });
  const style = document.createElement("style");
  style.textContent = tokens + css + historyCss + folioCss;
  shadow.appendChild(style);
  const root = document.createElement("div");
  root.className = "bc-root";
  shadow.appendChild(root);

  createRoot(root).render(
    <StrictMode>
      <ErrorBoundary>
        <App title={config.title || PRODUCT_NAME} hostMode={config.hostSession !== undefined} />
      </ErrorBoundary>
    </StrictMode>,
  );
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", mount);
} else {
  mount();
}
