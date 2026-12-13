import { Navigate, Outlet, useLocation } from "react-router";

import { EnrollmentRequiredPage } from "../pages/EnrollmentRequiredPage";

import { useSession } from "./context";
import { loginLocation } from "./safe-redirect";
import { resolveGate, type SessionPage } from "./state";

/**
 * Garde de toute route authentifiée (réutilisable telle quelle par E3). Sans session : connexion, en retenant la
 * page demandée. Session à compléter (mot de passe temporaire, entreprise à choisir) : l'étape imposée.
 * Double authentification exigée mais non activée : écran bloquant, aucune navigation possible.
 */
export function RequireSession({ page }: { readonly page: SessionPage }) {
  const session = useSession();
  const location = useLocation();
  if (session.status === "anonymous") {
    const requested = `${location.pathname}${location.search}${location.hash}`;
    return <Navigate to={loginLocation(requested)} replace />;
  }
  const gate = resolveGate(session.me, page);
  if (gate.kind === "redirect") {
    return <Navigate to={gate.to} replace />;
  }
  if (gate.kind === "enroll") {
    return <EnrollmentRequiredPage />;
  }
  return <Outlet />;
}
