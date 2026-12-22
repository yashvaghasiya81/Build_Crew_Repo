// The chat inside the iframe that customer websites show (spec 018 FR-004, FR-010). Same panel,
// chat and history as the CubexHR widget (App.tsx), so both always look alike; what differs is
// the SSO sign-in, the customer's colour and logo, and that widget.js on the page owns the chat
// button. Build: `npm run build:frame` writes ../embed/frame.js and ../embed/embed.css.
// The page is served by the API under a CSP: no inline script or <style>.

import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { ErrorBoundary } from "./ErrorBoundary";
import { setApiUrl } from "./api";
import { applyBrandColor } from "./brandColor";
import "./tokens.css";
import "./styles.css";
import "./history.css";
import "./folio.css";
import "./frame.css";

setApiUrl("/api");
const { tenant = "", title = "Chat", color = "" } = document.body.dataset;
applyBrandColor(color);

/** The company's own logo, or its first letter on the brand colour when it has none. */
function CompanyLogo() {
  const [missing, setMissing] = useState(false);
  if (missing) return <span className="fr-letter" aria-hidden="true">{title.trim().charAt(0).toUpperCase() || "C"}</span>;
  return <img className="fr-logo" src={`/embed/logos/${encodeURIComponent(tenant)}.svg`} alt=""
              width={30} height={30} onError={() => setMissing(true)} />;
}

// Only "close me" is sent, no data, so any parent may receive it (frame-ancestors limits who that is).
const close = () => window.parent.postMessage({ type: "build-crew-widget-close" }, "*");

// The page reopened the panel: put the cursor back in the question box.
window.addEventListener("focus", () => {
  if (document.activeElement === document.body) {
    document.querySelector<HTMLElement>(".bc-body:not([hidden]) textarea")?.focus();
  }
});

createRoot(document.getElementById("app")!).render(
  <StrictMode>
    <div className="bc-root">
      <ErrorBoundary>
        <App title={title} frame={{ tenant, logo: <CompanyLogo />, onClose: close }} />
      </ErrorBoundary>
    </div>
  </StrictMode>,
);
