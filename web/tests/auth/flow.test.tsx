// @vitest-environment jsdom
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";

import {
  COMPANIES,
  createFakeApi,
  json,
  me,
  PASSWORD,
  problem,
  renderApp,
  sessionOut,
  type FakeApi,
} from "./fake-api";
import "../dom-shims";
import { signOutFromMenu } from "../shell/helpers";

const LOGIN = "/api/v1/auth/login";
const ME = "/api/v1/auth/me";
const LOGOUT = "/api/v1/auth/logout";

let api: FakeApi;

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  api = createFakeApi();
  api.on("GET", ME, problem(401, "session_required"));
});
afterEach(cleanup);

/** Après connexion réussie, `/auth/me` rend la session ouverte. */
function loginSucceeds(user = me()) {
  api.on("POST", LOGIN, json(sessionOut(user)));
  api.on("GET", ME, () =>
    api.callsTo("POST", LOGIN).length > 0 ? json(user) : problem(401, "session_required"),
  );
}

function fill(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label, { selector: "input" }), { target: { value } });
}

async function signIn(email = "admin@dev.vorpal.test", password = PASSWORD) {
  await screen.findByRole("heading", { name: fr.auth.login.title });
  fill(fr.auth.login.identifier, email);
  fill(fr.auth.login.password, password);
  fireEvent.click(screen.getByRole("button", { name: fr.auth.login.submit }));
}

describe("démarrage", () => {
  it("affiche la connexion, sans message, quand il n'y a pas de session", async () => {
    renderApp(api, "/");
    expect(screen.getByRole("status").textContent).toBe(fr.auth.session.loading);
    expect(await screen.findByRole("heading", { name: fr.auth.login.title })).toBeDefined();
    expect(screen.queryByText(fr.auth.notice.expired)).toBeNull();
  });

  it("annonce une session expirée quand le serveur le dit", async () => {
    api.on("GET", ME, problem(401, "session_expired"));
    renderApp(api, "/");
    expect(await screen.findByText(fr.auth.notice.expired)).toBeDefined();
  });

  it("une panne n'est jamais prise pour une session absente : erreur et « Réessayer »", async () => {
    api.on("GET", ME, problem(503, "service_unavailable", { request_id: "req-503" }));
    renderApp(api, "/");
    expect(await screen.findByText(fr.auth.session.failed)).toBeDefined();
    expect(screen.queryByRole("heading", { name: fr.auth.login.title })).toBeNull();
    expect(screen.getByText(fr.errors.codes.service_unavailable)).toBeDefined();

    api.on("GET", ME, problem(401, "session_required"));
    fireEvent.click(screen.getByRole("button", { name: fr.auth.session.retry }));
    expect(await screen.findByRole("heading", { name: fr.auth.login.title })).toBeDefined();
  });

  it("une session déjà ouverte mène à l'accueil, et /connexion y renvoie", async () => {
    api.on("GET", ME, json(me()));
    renderApp(api, "/connexion");
    expect(await screen.findByRole("heading", { name: fr.shell.home.title })).toBeDefined();
  });
});

describe("connexion", () => {
  it("ouvre la session, relit /auth/me et envoie CSRF sur les écritures suivantes", async () => {
    loginSucceeds();
    api.on("POST", LOGOUT, new Response(null, { status: 204 }));
    renderApp(api, "/");
    await signIn("  admin@dev.vorpal.test  ");
    expect(await screen.findByRole("heading", { name: fr.shell.home.title })).toBeDefined();
    expect(api.callsTo("POST", LOGIN)[0]?.body).toEqual({
      email: "admin@dev.vorpal.test",
      password: PASSWORD,
      trust_device: false,
    });
    expect(api.callsTo("POST", LOGIN)[0]?.headers.has("X-CSRF-Token")).toBe(false);

    await signOutFromMenu();
    await screen.findByRole("heading", { name: fr.auth.login.title });
    expect(api.callsTo("POST", LOGOUT)[0]?.headers.get("X-CSRF-Token")).toBe("jeton-csrf-1");
  });

  it("valide les champs sans appeler le serveur", async () => {
    renderApp(api, "/");
    await screen.findByRole("heading", { name: fr.auth.login.title });
    fireEvent.click(screen.getByRole("button", { name: fr.auth.login.submit }));
    expect(await screen.findByText(fr.auth.validation.identifierRequired)).toBeDefined();
    fill(fr.auth.login.identifier, "pas-un-email");
    fireEvent.click(screen.getByRole("button", { name: fr.auth.login.submit }));
    expect(await screen.findByText(fr.auth.validation.identifierInvalid)).toBeDefined();
    fill(fr.auth.login.identifier, "a@b.cd");
    fireEvent.click(screen.getByRole("button", { name: fr.auth.login.submit }));
    expect(await screen.findByText(fr.auth.validation.passwordRequired)).toBeDefined();
    expect(api.callsTo("POST", LOGIN)).toHaveLength(0);
    expect(document.activeElement).toBe(screen.getByLabelText(fr.auth.login.password));
  });

  it("identifiants faux : message générique, mot de passe effacé, focus sur le mot de passe", async () => {
    api.on("POST", LOGIN, problem(401, "invalid_credentials", { request_id: "r1" }));
    renderApp(api, "/");
    await signIn();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(fr.errors.codes.invalid_credentials);
    expect(alert.textContent).not.toContain("Détail technique");
    const field = screen.getByLabelText<HTMLInputElement>(fr.auth.login.password);
    expect(field.value).toBe("");
    expect(document.activeElement).toBe(field);
    expect(screen.getByLabelText<HTMLInputElement>(fr.auth.login.identifier).value).toBe(
      "admin@dev.vorpal.test",
    );
  });

  it("un code d'erreur inconnu donne un repli et une référence, jamais le texte du serveur", async () => {
    api.on("POST", LOGIN, problem(500, "code_tout_neuf", { request_id: "req-abc123" }));
    renderApp(api, "/");
    await signIn();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(fr.errors.unknown);
    expect(alert.textContent).toContain("req-abc123");
    expect(alert.textContent).not.toContain("Titre technique");
  });

  it("une panne réseau est traduite", async () => {
    api.on("POST", LOGIN, () => {
      throw new TypeError("fetch failed");
    });
    renderApp(api, "/");
    await signIn();
    expect((await screen.findByRole("alert")).textContent).toContain(fr.errors.codes.network_error);
  });

  it("un seul envoi pendant l'attente, bouton désactivé et état annoncé", async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    api.on("POST", LOGIN, async () => {
      await gate;
      return problem(401, "invalid_credentials");
    });
    renderApp(api, "/");
    await signIn();
    const button = await screen.findByRole<HTMLButtonElement>("button", { name: fr.auth.login.submitting });
    expect(button.disabled).toBe(true);
    fireEvent.click(button);
    fireEvent.submit(button.closest("form") as HTMLFormElement);
    release();
    await screen.findByRole("alert");
    expect(api.callsTo("POST", LOGIN)).toHaveLength(1);
  });

  it("appareil de confiance : trust_device et device_id valides, mémorisés seuls", async () => {
    loginSucceeds();
    renderApp(api, "/");
    await screen.findByRole("heading", { name: fr.auth.login.title });
    fireEvent.click(screen.getByLabelText(fr.auth.login.trustDevice));
    await signIn();
    await screen.findByRole("heading", { name: fr.shell.home.title });
    const body = api.callsTo("POST", LOGIN)[0]?.body as Record<string, unknown>;
    expect(body.trust_device).toBe(true);
    expect(body.device_id).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(window.localStorage.getItem("vorpal.device")).toBe(body.device_id);
  });

  it("ne met jamais mot de passe, jeton CSRF ni session dans le stockage du navigateur", async () => {
    loginSucceeds();
    api.on("POST", LOGOUT, new Response(null, { status: 204 }));
    renderApp(api, "/");
    await signIn();
    await screen.findByRole("heading", { name: fr.shell.home.title });
    const dump = JSON.stringify([
      ...Object.entries(window.localStorage),
      ...Object.entries(window.sessionStorage),
    ]);
    expect(dump).not.toContain(PASSWORD);
    expect(dump).not.toContain("jeton-csrf-1");
    expect(Object.keys(window.localStorage).sort()).toEqual(["vorpal.lang"]);
    expect(window.sessionStorage.length).toBe(0);
  });

  it("retrouve la page demandée après la connexion (et ignore une cible hostile)", async () => {
    loginSucceeds();
    renderApp(api, "/connexion?suite=%2Fdesign");
    await signIn();
    expect(await screen.findByRole("heading", { name: fr.demo.title })).toBeDefined();

    cleanup();
    const hostile = createFakeApi();
    hostile.on("GET", ME, problem(401, "session_required"));
    hostile.on("POST", LOGIN, json(sessionOut(me())));
    hostile.on("GET", ME, () =>
      hostile.callsTo("POST", LOGIN).length > 0 ? json(me()) : problem(401, "session_required"),
    );
    const services = renderApp(hostile, "/connexion?suite=%2F%2Fevil.test");
    await signIn();
    await screen.findByRole("heading", { name: fr.shell.home.title });
    expect(services.router.state.location.pathname).toBe("/");
  });

  it("se lit en anglais", async () => {
    renderApp(api, "/", "en");
    expect(await screen.findByRole("heading", { name: en.auth.login.title })).toBeDefined();
    expect(screen.getByLabelText(en.auth.login.password)).toBeDefined();
    expect(document.documentElement.lang).toBe("en");
  });
});

describe("second facteur", () => {
  it("demande le code puis renvoie le mot de passe avec lui", async () => {
    let attempts = 0;
    api.on("POST", LOGIN, (call) => {
      const body = call.body as { totp_code?: string };
      if (body.totp_code === undefined) return problem(401, "totp_required");
      attempts += 1;
      return body.totp_code === "123456" ? json(sessionOut(me())) : problem(401, "totp_invalid");
    });
    api.on("GET", ME, (call) =>
      attempts > 0 && api.callsTo("POST", LOGIN).at(-1) !== undefined && call.method === "GET"
        ? lastLoginWorked()
        : problem(401, "session_required"),
    );
    const lastLoginWorked = () => {
      const last = api.callsTo("POST", LOGIN).at(-1)?.body as { totp_code?: string };
      return last.totp_code === "123456" ? json(me()) : problem(401, "session_required");
    };
    renderApp(api, "/");
    await signIn();
    expect(await screen.findByRole("heading", { name: fr.auth.totp.title })).toBeDefined();
    expect(document.activeElement).toBe(screen.getByLabelText(fr.auth.totp.code));

    fill(fr.auth.totp.code, "000000");
    fireEvent.click(screen.getByRole("button", { name: fr.auth.totp.submit }));
    expect((await screen.findByRole("alert")).textContent).toContain(fr.errors.codes.totp_invalid);
    expect(screen.getByLabelText<HTMLInputElement>(fr.auth.totp.code).value).toBe("");

    fill(fr.auth.totp.code, " 123456 ");
    fireEvent.click(screen.getByRole("button", { name: fr.auth.totp.submit }));
    expect(await screen.findByRole("heading", { name: fr.shell.home.title })).toBeDefined();
    const last = api.callsTo("POST", LOGIN).at(-1)?.body;
    expect(last).toMatchObject({ password: PASSWORD, totp_code: "123456" });
  });

  it("« Changer de compte » revient au premier écran et oublie le mot de passe", async () => {
    api.on("POST", LOGIN, problem(401, "totp_required"));
    renderApp(api, "/");
    await signIn();
    await screen.findByRole("heading", { name: fr.auth.totp.title });
    fireEvent.click(screen.getByRole("button", { name: fr.auth.totp.back }));
    expect(await screen.findByRole("heading", { name: fr.auth.login.title })).toBeDefined();
    expect(screen.getByLabelText<HTMLInputElement>(fr.auth.login.password).value).toBe("");
  });
});

describe("limitation des tentatives", () => {
  it("affiche le délai, bloque l'envoi puis le rétablit à la fin", async () => {
    api.on("POST", LOGIN, problem(429, "too_many_attempts", {}, { "Retry-After": "2" }));
    renderApp(api, "/");
    await signIn();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("0:02");
    const button = screen.getByRole<HTMLButtonElement>("button", { name: fr.auth.login.submit });
    expect(button.disabled).toBe(true);
    expect(screen.getByRole("timer")).toBeDefined();
    await waitFor(() => {
      expect(button.disabled).toBe(false);
    }, { timeout: 4000 });
    expect(screen.queryByRole("timer")).toBeNull();
  });

  it("sans en-tête Retry-After : message sans durée et pas de blocage indéfini", async () => {
    api.on("POST", LOGIN, problem(429, "too_many_attempts"));
    renderApp(api, "/");
    await signIn();
    expect((await screen.findByRole("alert")).textContent).toContain(fr.auth.rateLimit.withoutDelay);
    expect(screen.getByRole<HTMLButtonElement>("button", { name: fr.auth.login.submit }).disabled).toBe(false);
  });
});

describe("choix de l'entreprise", () => {
  const two = me({ entreprise: null, entreprises: [COMPANIES.ACME, COMPANIES.BETA], role: null, permissions: [] });

  it("propose les entreprises puis ouvre celle qui est choisie", async () => {
    loginSucceeds(two);
    api.on("POST", "/api/v1/auth/company", json(sessionOut(me({ entreprise: COMPANIES.BETA, csrf_token: "jeton-2" }))));
    renderApp(api, "/");
    await signIn();
    expect(await screen.findByRole("heading", { name: fr.auth.company.title })).toBeDefined();
    api.on("GET", ME, json(me({ entreprise: COMPANIES.BETA, entreprises: two.entreprises, csrf_token: "jeton-2" })));
    fireEvent.click(screen.getByRole("button", { name: "Ouvrir Beta Services" }));
    expect(await screen.findByRole("heading", { name: fr.shell.home.title })).toBeDefined();
    expect(api.callsTo("POST", "/api/v1/auth/company")[0]?.body).toEqual({ entreprise: "beta" });
    expect(api.callsTo("POST", "/api/v1/auth/company")[0]?.headers.get("X-CSRF-Token")).toBe("jeton-csrf-1");
  });

  it("aucune entreprise : message clair et déconnexion possible", async () => {
    loginSucceeds(me({ entreprise: null, entreprises: [], role: null, permissions: [] }));
    api.on("POST", LOGOUT, new Response(null, { status: 204 }));
    renderApp(api, "/");
    await signIn();
    expect(await screen.findByText(fr.auth.company.none)).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: fr.auth.home.signOut }));
    expect(await screen.findByRole("heading", { name: fr.auth.login.title })).toBeDefined();
  });

  it("une entreprise refusée par le serveur est expliquée", async () => {
    loginSucceeds(two);
    api.on("POST", "/api/v1/auth/company", problem(403, "company_suspended"));
    renderApp(api, "/");
    await signIn();
    await screen.findByRole("heading", { name: fr.auth.company.title });
    fireEvent.click(screen.getByRole("button", { name: "Ouvrir Acme Logistique" }));
    expect((await screen.findByRole("alert")).textContent).toContain(fr.errors.codes.company_suspended);
  });
});

describe("mot de passe temporaire", () => {
  const temporary = me({ must_change_password: true, entreprise: null, entreprises: [COMPANIES.ACME], role: null, permissions: [] });

  async function toPasswordScreen() {
    loginSucceeds(temporary);
    renderApp(api, "/");
    await signIn();
    await screen.findByRole("heading", { name: fr.auth.password.title });
  }

  it("force l'écran de changement et empêche toute autre page", async () => {
    await toPasswordScreen();
    cleanup();
    const services = renderApp(api, "/");
    await screen.findByRole("heading", { name: fr.auth.password.title });
    expect(services.router.state.location.pathname).toBe("/mot-de-passe");
    await act(async () => {
      await services.router.navigate("/entreprise");
    });
    await waitFor(() => {
      expect(services.router.state.location.pathname).toBe("/mot-de-passe");
    });
  });

  it("contrôle la confirmation sans appeler le serveur", async () => {
    await toPasswordScreen();
    fill(fr.auth.password.current, "temporaire-1");
    fill(fr.auth.password.next, "Nouveau-mot-de-passe-1");
    fill(fr.auth.password.confirm, "Autre-chose");
    fireEvent.click(screen.getByRole("button", { name: fr.auth.password.submit }));
    expect(await screen.findByText(fr.auth.validation.confirmMismatch)).toBeDefined();
    expect(api.callsTo("POST", "/api/v1/auth/password")).toHaveLength(0);
  });

  it("succès : retour à la connexion avec le message, sans page retenue", async () => {
    await toPasswordScreen();
    api.on("POST", "/api/v1/auth/password", new Response(null, { status: 204 }));
    fill(fr.auth.password.current, "temporaire-1");
    fill(fr.auth.password.next, "Nouveau-mot-de-passe-1");
    fill(fr.auth.password.confirm, "Nouveau-mot-de-passe-1");
    fireEvent.click(screen.getByRole("button", { name: fr.auth.password.submit }));
    expect(await screen.findByText(fr.auth.notice.passwordChanged)).toBeDefined();
    expect(api.callsTo("POST", "/api/v1/auth/password")[0]?.body).toEqual({
      current_password: "temporaire-1",
      new_password: "Nouveau-mot-de-passe-1",
    });
    expect(window.location.search).toBe("");
  });

  it("mot de passe actuel faux et mot de passe refusé : messages propres à l'écran", async () => {
    await toPasswordScreen();
    api.on("POST", "/api/v1/auth/password", problem(401, "invalid_credentials"));
    fill(fr.auth.password.current, "faux");
    fill(fr.auth.password.next, "Nouveau-mot-de-passe-1");
    fill(fr.auth.password.confirm, "Nouveau-mot-de-passe-1");
    fireEvent.click(screen.getByRole("button", { name: fr.auth.password.submit }));
    expect((await screen.findByRole("alert")).textContent).toContain(fr.auth.password.currentWrong);

    api.on("POST", "/api/v1/auth/password", problem(422, "password_too_short"));
    fill(fr.auth.password.current, "temporaire-1");
    fireEvent.click(screen.getByRole("button", { name: fr.auth.password.submit }));
    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain(fr.errors.codes.password_too_short);
    });
  });
});

describe("double authentification exigée mais absente", () => {
  it("bloque l'application, sans fonction d'enrôlement factice", async () => {
    api.on("GET", ME, json(me({ must_enroll_2fa: true })));
    api.on("POST", LOGOUT, new Response(null, { status: 204 }));
    renderApp(api, "/");
    expect(await screen.findByText(fr.auth.enroll.body)).toBeDefined();
    expect(screen.queryByRole("heading", { name: fr.shell.home.title })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: fr.auth.home.signOut }));
    expect(await screen.findByRole("heading", { name: fr.auth.login.title })).toBeDefined();
  });
});

describe("session expirée pendant l'utilisation", () => {
  it("redirige UNE fois vers la connexion avec le message, même avec plusieurs 401 simultanés", async () => {
    api.on("GET", ME, json(me()));
    const services = renderApp(api, "/");
    await screen.findByRole("heading", { name: fr.shell.home.title });
    const visited: string[] = [];
    services.router.subscribe((state) => {
      visited.push(state.location.pathname);
    });
    api.on("GET", "/api/v1/company", problem(401, "session_expired"));
    api.on("GET", "/api/v1/users", problem(401, "session_expired"));
    await Promise.allSettled([
      services.api.http.GET("/api/v1/company"),
      services.api.http.GET("/api/v1/users"),
      services.api.http.GET("/api/v1/company"),
    ]);
    expect(await screen.findByText(fr.auth.notice.expired)).toBeDefined();
    expect(visited.filter((path) => path === "/connexion")).toHaveLength(1);
    expect(services.api.csrf.get()).toBeNull();
    expect(services.queryClient.getQueryCache().getAll().map((query) => query.queryKey[0])).toEqual(["session"]);
  });

  it("la déconnexion avec un 401 aboutit au même résultat, sans erreur affichée", async () => {
    api.on("GET", ME, json(me()));
    api.on("POST", LOGOUT, problem(401, "session_expired"));
    renderApp(api, "/");
    await screen.findByRole("heading", { name: fr.shell.home.title });
    await signOutFromMenu();
    expect(await screen.findByRole("heading", { name: fr.auth.login.title })).toBeDefined();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("une déconnexion qui échoue (réseau) garde la session et l'explique", async () => {
    api.on("GET", ME, json(me()));
    api.on("POST", LOGOUT, () => {
      throw new TypeError("fetch failed");
    });
    renderApp(api, "/");
    await screen.findByRole("heading", { name: fr.shell.home.title });
    await signOutFromMenu();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(fr.errors.codes.network_error)).toBeDefined();
    expect(screen.getByRole("heading", { name: fr.shell.home.title })).toBeDefined();
  });
});
