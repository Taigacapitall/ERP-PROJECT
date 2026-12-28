# Rapport F3 — API et widgets du tableau de bord

Base : branche `feature/f2-agregats-ventes` (`94c1f34`), sur autorisation de Josh, F2 n'étant pas encore sur `main`.
Décisions et raisons : `docs/adr/ADR-050.md`.

## Résultats
| Contrôle | Résultat |
|---|---|
| pytest ciblé (PostgreSQL 16 et SQLite) | 244 réussis, 1 échec (nom de modèle en double) corrigé, puis 51/51 (contrat et F3) |
| Core protégé | OK |
| Vitest | 951/951 |
| Typecheck, lint, build, thème, contrat d'API, build reproductible | OK |
| Lecture sur 3 ans, 2 devises, PostgreSQL | 36 ms (SQLite : 32 ms) |
| API réelle sur 3 ans (HTTP, 4 périodes) | 22 à 98 ms, limite 500 ms |
| Playwright auth, J2, blocage | 21/21 |
| Playwright tableau de bord, coquille, J1 | 23 réussis, 1 échec (ci-dessous) |
| Playwright PWA et mobile | 4/4 |

Les contrôles de `verify_f3.sh` sont relancés par le script lui-même.

## Non réussi ou non fait
- `ventes-j1` « J1 nominal » : le PDF reçu par le test fait 0 octet. Même échec sans les fichiers F3. Cause non établie (le navigateur utilisé ici n'est pas celui de la CI).
- Suite pytest complète non lancée (demandé). Parcours `e2e:e6` et `e2e:j1` non lancés.
- Essais faits avec Node 22, Python 3.12, PostgreSQL 16 sous Linux ; pas sur la machine de Josh.
- Sans worker, le tableau de bord affiche « Calcul des chiffres en cours » : le worker doit tourner en production.
- Aucune maquette validée de l'écran final : la maquette 1 est suivie avec les omissions de l'ADR-050.

## Hors F3, observé
Sans taux de change, l'écriture comptable d'une facture en CDF échoue (déjà signalé par F2).
