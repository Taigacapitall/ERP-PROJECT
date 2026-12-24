// État de la PWA (installation, nouvelle version). Aucune donnée d'entreprise ici.

/** `beforeinstallprompt` n'est pas dans les types du DOM. */
export interface InstallPromptEvent extends Event {
  prompt: () => Promise<unknown>;
}

export interface PwaState {
  readonly installPrompt: InstallPromptEvent | null;
  readonly installed: boolean;
  readonly updateReady: boolean;
}

const INITIAL: PwaState = { installPrompt: null, installed: false, updateReady: false };

let state = INITIAL;
let applyUpdate: () => void = () => undefined;
const listeners = new Set<() => void>();

function set(patch: Partial<PwaState>): void {
  state = { ...state, ...patch };
  listeners.forEach((listener) => {
    listener();
  });
}

export const getPwaState = (): PwaState => state;

export function subscribePwa(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function resetPwaState(): void {
  applyUpdate = () => undefined;
  set(INITIAL);
}

export function listenForInstall(target: Window): void {
  target.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    set({ installPrompt: event as InstallPromptEvent });
  });
  target.addEventListener("appinstalled", () => {
    set({ installPrompt: null, installed: true });
  });
}

export async function promptInstall(): Promise<void> {
  const event = state.installPrompt;
  if (event === null) return;
  set({ installPrompt: null }); // un même événement ne sert qu'une fois
  await event.prompt();
}

export function activateUpdate(): void {
  applyUpdate();
}

/**
 * Enregistre le worker. JAMAIS de rechargement sans clic : une saisie en cours ne doit pas être perdue.
 * Si un autre onglet a activé la nouvelle version, le bandeau propose de recharger celui-ci.
 */
export async function watchServiceWorker(container: ServiceWorkerContainer, reload: () => void): Promise<void> {
  let controlled = container.controller !== null;
  let requested = false;
  let replaced = false;
  container.addEventListener("controllerchange", () => {
    if (requested) {
      reload();
    } else if (controlled) {
      replaced = true;
      set({ updateReady: true });
    }
    controlled = true;
  });

  const registration = await container.register("/sw.js", { updateViaCache: "none" });

  const offer = () => {
    applyUpdate = () => {
      const waiting = registration.waiting;
      if (replaced || waiting === null) {
        reload();
        return;
      }
      requested = true;
      waiting.postMessage("skip-waiting");
    };
    set({ updateReady: true });
  };
  applyUpdate = reload;

  if (registration.waiting !== null && container.controller !== null) offer();
  registration.addEventListener("updatefound", () => {
    const worker = registration.installing;
    worker?.addEventListener("statechange", () => {
      if (worker.state === "installed" && container.controller !== null) offer();
    });
  });
  // Une application installée reste ouverte longtemps : on revérifie au retour sur la fenêtre.
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      registration.update().catch(() => undefined); // hors ligne : nouvel essai au prochain retour
    }
  });
}
