# Rapport J2 : file d'écriture idempotente (26/12/2026)

## Ce qui est livré
File (`offline-core/src/queue.ts`), envoi et stockage (`web/src/offline/queue/`), les trois formulaires utilisables hors ligne,
liste avec compteur, avertissement à la déconnexion, tests, ADR-043. Aucun changement serveur, aucune dépendance.

## Résultats réellement exécutés
L'environnement n'avait **pas de réseau** (ni npm, ni PyPI, ni PostgreSQL).

| Contrôle | Résultat |
|---|---|
| `tsc` sur `offline-core` | OK |
| Les 12 cas de `queue.test.ts`, lancés avec un substitut de Vitest (`tsx`) | 12/12 |
| IndexedDB réel dans Chromium, envoi simulé : 100 ajouts, 2 onglets, onglet fermé pendant l'envoi | ordre gardé, 100 envoyées, 0 restante |
| Syntaxe des fichiers TS/TSX touchés | aucune erreur (ce n'est pas un typage) |
| Patch appliqué deux fois | idempotent |

## NON exécuté
Typage de l'application, ESLint, Vitest, build, pytest, tous les parcours Playwright. La cible « 100 opérations en moins de
30 s » **n'est pas mesurée contre l'API réelle**. Le refus d'un identifiant réutilisé (Q-3) vient de la **lecture du code**
(`versioned.py`, `insert_new`) ; `tests/plateforme/test_j2_replay.py` le prouvera ou non chez vous.
Attendez-vous à des corrections de typage ou de lint au premier passage : renvoyez-moi la sortie.

## Vérifier
`bash verify_j2.sh "<dépôt>"`. Le parcours contre l'API réelle demande l'API (port 8100) et le web (port 5174) lancés comme
dans `docs/DEVELOPPEMENT.md`, avec `VORPAL_CONTROL_DATABASE_URL`. Sans eux, le script finit volontairement en échec.

## Changements visibles
- Hors ligne, « Nouveau client », « Enregistrer un paiement » et « Nouvelle facture » sont actifs ; le bandeau ne dit plus « Lecture seule ».
- Le parcours J1 est ajusté en conséquence.

## Décisions et limites
Voir ADR-043. À confirmer par Josh : la conservation de la file après déconnexion (décision 10). Essai manuel conseillé :
couper le réseau, saisir les trois opérations, revenir en ligne. Les listes et la fiche client doivent avoir été consultées
en ligne pour être choisies hors ligne.
