// Cubegle Assistant website (spec 010 FR-001, spec 011).
// - The token lives in React state only, never in localStorage/sessionStorage (005 FR-017).
// - Every answer, follow-up and excerpt is rendered as a React text node, never as HTML or
//   markdown, so markup in a document shows as text and never runs (005 FR-016).
// - Logout, or any 401 from the API, clears the token and the conversation (005 FR-018);
//   a 401 also leaves a one-shot "session ended" note on the login page (006 FR-020).

import { useEffect, useState } from "react";
import { AdminPage } from "./admin/AdminPage";
import { logout, me } from "./api";
import { TEXT } from "./brand";
import { ChatPage } from "./ChatPage";
import { Login } from "./Login";

type Session = { token: string; email: string };
type View = "chat" | "admin";

// Spec 017: /admin opens the admin panel (shown only to admins; the server enforces it).
const initialView = (): View => (window.location.pathname.startsWith("/admin") ? "admin" : "chat");

export default function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [view, setView] = useState<View>(initialView);
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null);

  useEffect(() => {
    setIsAdmin(null);
    if (!session) return;
    me(session.token).then((m) => setIsAdmin(m.role === "admin")).catch(() => setIsAdmin(false));
  }, [session]);

  const go = (next: View) => {
    setView(next);
    window.history.pushState(null, "", next === "admin" ? "/admin" : "/");
  };
  const unauthorized = () => {
    setNotice(TEXT.sessionEnded);
    setSession(null);
  };

  if (!session) {
    return (
      <Login
        notice={notice}
        onLogin={(token, email) => {
          setNotice(null);
          setSession({ token, email });
        }}
      />
    );
  }
  if (view === "admin") {
    if (isAdmin === null) return <div className="admin-denied"><p>Loading…</p></div>;
    if (!isAdmin) {
      return (
        <div className="admin-denied">
          <p>The admin panel is only for your company's admins.</p>
          <button type="button" className="primary-button" onClick={() => go("chat")}>Back to chat</button>
        </div>
      );
    }
    return <AdminPage token={session.token} email={session.email} onBack={() => go("chat")} onUnauthorized={unauthorized} />;
  }
  return (
    <ChatPage
      key={session.token}
      token={session.token}
      email={session.email}
      onLogout={async () => {
        await logout(session.token);
        setSession(null);
      }}
      onUnauthorized={unauthorized}
      onAdmin={isAdmin ? () => go("admin") : undefined}
    />
  );
}
