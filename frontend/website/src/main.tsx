import "@fontsource-variable/schibsted-grotesk";
import { Component, ReactNode, StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { PRODUCT_NAME } from "./brand";
import "./tokens.css";
import "./styles.css";
import "./history.css";
import "./folio.css";

// Shows a message instead of a blank page if rendering ever fails.
class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error: unknown) {
    console.error(error);
  }
  render() {
    if (this.state.failed) {
      return (
        <main className="crash" role="alert">
          <h1>{PRODUCT_NAME}</h1>
          <p>The page stopped working. Reload it and sign in again.</p>
        </main>
      );
    }
    return this.props.children;
  }
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </StrictMode>,
);
