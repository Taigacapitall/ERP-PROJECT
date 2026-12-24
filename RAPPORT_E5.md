# Rapport E5 — PWA installable

## Vérifié par Claude (ciblé sur le code modifié)
| Contrôle | Résultat |
|---|---|
| Patch appliqué deux fois sur une copie | réussi, idempotent |
| Syntaxe des fichiers TypeScript écrits ou modifiés | réussie (pas un contrôle de types complet) |
| `tsc` strict sur `store.ts` et `platform.ts` | réussi |
| Détecteur de chaînes en dur sur le code touché | 2 défauts trouvés puis corrigés |
| Worker généré, Chromium réel, application factice | reproductible, installable (0 erreur CDP), démarre hors ligne, `/api` absent du cache, mise à jour seulement après accord |

## Non exécuté par Claude ; à valider par `verify_e5.sh`
`api:check`, `theme:check`, typecheck complet, lint, Vitest, build réel, `repro`, Playwright PWA et mobile. Pas de registre npm ici, donc pas de dépendances du projet. La consultation mobile (P-10) n'a pas été observée : aucun ajustement d'affichage n'a été fait.

## Décisions
Voir `docs/adr/ADR-037.md`.

## Essai manuel (Josh)
- [ ] `npm run build && npm run preview`, ouvrir http://127.0.0.1:4173 (API démarrée) dans Chrome ou Edge.
- [ ] Menu profil, « Installer l'application » : l'application s'ouvre dans sa fenêtre.
- [ ] Couper le réseau, relancer : le bandeau hors ligne apparaît.
- [ ] Sur téléphone, seulement avec une adresse HTTPS.
- [ ] Contrôler le rendu de l’icône (`web/public/icons/icon-512.png`).
