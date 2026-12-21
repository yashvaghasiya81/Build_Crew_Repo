// Cubegle Assistant website (spec 010 FR-001, spec 011).
// - The token lives in React state only, never in localStorage/sessionStorage (005 FR-017).
// - Every answer, follow-up and excerpt is rendered as a React text node, never as HTML or
//   markdown, so markup in a document shows as text and never runs (005 FR-016).
// - Logout, or any 401 from the API, clears the token and the conversation (005 FR-018);
//   a 401 also leaves a one-shot "session ended" note on the login page (006 FR-020).

import { useState } from "react";
import { logout } from "./api";
import { TEXT } from "./brand";
import { ChatPage } from "./ChatPage";
import { Login } from "./Login";

type Session = { token: string; email: string };

export default function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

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
  return (
    <ChatPage
      key={session.token}
      token={session.token}
      email={session.email}
      onLogout={async () => {
        await logout(session.token);
        setSession(null);
      }}
      onUnauthorized={() => {
        setNotice(TEXT.sessionEnded);
        setSession(null);
      }}
    />
  );
}
