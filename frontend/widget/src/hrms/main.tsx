// CubexHR entry (dev host page on :5174, spec 012). Not part of widget.js: `npm run build`
// bundles only src/embed.tsx.
import "@fontsource-variable/inter";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { HrmsApp } from "./HrmsApp";
import "./hrms.css";

createRoot(document.getElementById("hrms-root")!).render(
  <StrictMode>
    <HrmsApp />
  </StrictMode>,
);
