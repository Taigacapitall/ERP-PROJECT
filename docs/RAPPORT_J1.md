# RAPPORT J1 — Lecture hors ligne

## Dépendances
E5 (`web/pwa/sw.js`), D7 (`GET /api/v1/changes`) et E6 (`components/ui/offline-banner.tsx`) sont présents.

## Livré
- `web/packages/offline-core` : modèle, `LocalStore`, cache cloisonné, synchronisation D7 (suppressions, 410).
- `web/src/offline` : IndexedDB, capture, démarrage hors ligne, bandeau, vues en lecture seule des quatre listes (français et anglais).
- Aucune route d'API ni aucun fichier Python modifié. Aucune dépendance ajoutée.
- Décisions et raisons : `docs/adr/ADR-039.md`.

## Résultats exécutés (environnement de Claude)
| Contrôle | Résultat |
|---|---|
| `typecheck` (dont offline-core sans DOM), `lint` | verts |
| Vitest, suite complète | 918 / 918 |
| `build` | réussi, avec l'avertissement de taille ci-dessous |
| Playwright J1 (build + preview, service worker et IndexedDB réels) | 6 / 6 |
| Captures et axe E6 | 12 / 13 ; la capture `design-fr` échoue à l'identique SANS J1 (autre Chromium) |

## Non vérifié
- **Aucun test contre le vrai serveur** : le parcours J1 simule l'API. Le flux D7 réel (suppressions, 410) n'est prouvé que par des tests unitaires.
- Parcours existants qui exigent le serveur (`auth`, `shell`, `ventes-j1`, `pwa`) : non exécutés. pytest : non exécuté (consigne).
- Chromium 1243 utilisé au lieu de la révision attendue par Playwright.
- Safari et Firefox : non testés.

## Essai manuel conseillé
1. `npm run build && npm run preview`, serveur lancé ; se connecter et ouvrir les quatre listes.
2. Arrêter le serveur, recharger : les listes restent lisibles.
3. Redémarrer le serveur, « Réessayer la connexion » ; supprimer une donnée d'un autre poste puis revenir sur l'onglet et couper à nouveau.
4. Se déconnecter : outils du navigateur, IndexedDB `vorpal-offline`, vide.

## Risques et limites
- **PC partagé (H-9)** : le cache n'est pas chiffré. Se déconnecter après usage.
- La déconnexion ne fonctionne pas sans réseau. « Effacer les données de cet appareil » vide le cache, mais la session reste ouverte sur le serveur.
- Onglet ouvert depuis plus de 12 h sans contrôle de session : s'il perd le réseau, retour à la connexion, et une saisie en cours est perdue.
- Changer vers une entreprise suspendue vide aussi le cache de l'entreprise courante.
- Hors ligne, « Exporter » reste possible sur les lignes en cache (nom de fichier « … (en cache) »).
- Deux bandeaux en pointillé se suivent (celui d'E5 et celui de J1) : à fusionner.
- Démarrage : JavaScript initial d'environ 644 à 661 ko ; Vite signale désormais un fichier de plus de 650 ko.
- « J1 » désigne aussi le jalon Ventes (`ventes-j1.spec.ts`) ; les fichiers de cette brique sont sous `offline/`.
