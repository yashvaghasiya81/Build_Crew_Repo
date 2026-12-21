import { Component, ReactNode } from "react";

// Shows a message instead of an empty panel if rendering ever fails.
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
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
        <div className="bc-crash" role="alert">
          The assistant stopped working. Reload the page and sign in again.
        </div>
      );
    }
    return this.props.children;
  }
}
