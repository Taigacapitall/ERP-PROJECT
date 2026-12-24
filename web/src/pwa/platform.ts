export type InstallHint = "ios" | "macSafari" | "unsupported";

export function isStandalone(): boolean {
  const displayed = typeof window.matchMedia === "function" && window.matchMedia("(display-mode:standalone)").matches;
  return displayed || (navigator as Navigator & { standalone?: boolean }).standalone === true;
}

/** Sans `beforeinstallprompt`, seule la marche à suivre diffère : Safari sait installer, par ses propres menus. */
export function installHint(userAgent: string, touchPoints: number): InstallHint {
  const iPad = /Macintosh/.test(userAgent) && touchPoints > 1;
  if (/iPhone|iPad|iPod/.test(userAgent) || iPad) return "ios";
  const safari = /Macintosh.*Version\/.*Safari\//.test(userAgent) && !/Chrome|Chromium|Edg|OPR/.test(userAgent);
  return safari ? "macSafari" : "unsupported";
}
