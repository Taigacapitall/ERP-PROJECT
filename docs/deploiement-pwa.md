# Déploiement de la PWA (pour G6)

- HTTPS obligatoire (seule exception : `localhost`).
- `sw.js`, `manifest.webmanifest`, `index.html` : `Cache-Control: no-cache`.
- `assets/*` (noms avec empreinte) : `Cache-Control: public, max-age=31536000, immutable`.
- `manifest.webmanifest` : `Content-Type: application/manifest+json`.
- `/index.html` doit répondre 200 sans redirection.
