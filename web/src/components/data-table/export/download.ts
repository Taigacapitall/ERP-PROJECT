// Enregistrement d'un fichier (E7d) : `Blob`, lien temporaire, URL libérée juste après. Le seul fichier d'`export/`
// qui touche au DOM. Aucune copie du contenu n'est gardée.
export interface Downloader {
  (blob: Blob, filename: string): void;
}

export const downloadBlob: Downloader = (blob, filename) => {
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.rel = "noopener";
    link.hidden = true;
    document.body.append(link);
    try {
      link.click();
    } finally {
      link.remove();
    }
  } finally {
    // Libération différée : certains navigateurs lisent l'URL après le clic.
    setTimeout(() => {
      URL.revokeObjectURL(url);
    }, 0);
  }
};
