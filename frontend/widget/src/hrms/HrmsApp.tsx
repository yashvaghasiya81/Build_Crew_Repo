// CubexHR HRMS (spec 012): the host page the chatbot lives in on :5174.
// - Token and email live in React state only (spec 010 FR-017); a reload signs out.
// - After sign-in the session is handed to the chatbot (window.BuildCrewWidget.setSession), so
//   it never asks to log in again (FR-011). Log out ends the API session and clears the chatbot
//   (FR-013); a 401 seen by the chatbot signs both out with the session-ended note (FR-014).
import { useEffect, useState } from "react";
import { logout } from "../api";
import { TEXT } from "../brand";
import { ComingSoon } from "./ComingSoon";
import { Dashboard, type Punch } from "./Dashboard";
import { Profile } from "./Profile";
import { type Page, Shell, pageLabel } from "./Shell";
import { SignIn } from "./SignIn";
import { HRMS_NAME } from "./sample";

type Session = { token: string; email: string };

const NO_PUNCH: Punch = { inAt: null, outAt: null };

export function HrmsApp() {
  const [session, setSession] = useState<Session | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [page, setPage] = useState<Page>("overview");
  const [punch, setPunch] = useState<Punch>(NO_PUNCH);

  const endSession = (note: string | null) => {
    setSession(null);
    setPage("overview");
    setPunch(NO_PUNCH);
    setNotice(note);
  };

  // Hand the sign-in to the chatbot while signed in; take it back when the session ends.
  useEffect(() => {
    if (!session) return;
    window.BuildCrewWidget?.setSession({
      token: session.token,
      email: session.email,
      onSignedOut: () => endSession(TEXT.sessionEnded),
    });
    return () => window.BuildCrewWidget?.clearSession();
  }, [session]);

  useEffect(() => {
    document.title = session ? `${pageLabel(page)} · ${HRMS_NAME}` : `Sign in · ${HRMS_NAME}`;
  }, [session, page]);

  if (!session) {
    return (
      <SignIn notice={notice}
              onSignedIn={(token, email) => { setNotice(null); setSession({ token, email }); }} />
    );
  }

  const onLogout = async () => {
    await logout(session.token);
    endSession(null);
  };

  const onPunch = () =>
    setPunch((p) => (!p.inAt ? { inAt: new Date(), outAt: null } : p.outAt ? p : { ...p, outAt: new Date() }));

  return (
    <Shell email={session.email} page={page} onNavigate={setPage} onLogout={onLogout}>
      {page === "overview" ? (
        <Dashboard email={session.email} punch={punch} onPunch={onPunch} />
      ) : page === "profile" ? (
        <Profile email={session.email} />
      ) : (
        <ComingSoon label={pageLabel(page)} onHome={() => setPage("overview")} />
      )}
    </Shell>
  );
}
