# RAPPORT H4 (statut : parties 1 à 3 livrées, partie 3 à valider)

## Partie 1
Moteur `imports/executor.py` et 4 tests.

## Partie 2 : serveur
Base : `origin/main`, commit `0a181e8` (la partie 1 y est déjà fusionnée). Branche : `feature/h4-serveur`.

Livré : journal par ligne (schéma v5), writers clients/fournisseurs/articles, tâche `imports.execute`, verrou par lot,
états, API `confirm` / `progress` / `results` / `results.csv`, droits relus, audit `IMPORT_CONFIRM` et `IMPORT_FINISH`,
contrat OpenAPI et types web. Décisions et limites : `docs/adr/ADR-053.md`.

Tests : `tests/plateforme/test_h4_execution.py` (PostgreSQL 16, UTF-8).
Volume : 50 000 articles importés en 373 s (1 processeur, base locale). Lancer avec `VORPAL_H4_VOLUME=50000`.

Suite complète (PostgreSQL) : 3834 réussis, 12 ignorés, 18 échecs, tous corrigés : 14 tests attendaient le schéma 4, 1 ne
connaissait pas le nouveau CSV, 3 venaient de la configuration PostgreSQL locale. Les fichiers en échec ont été
relancés (285 réussis) ; la suite entière n'a pas été relancée ensuite.

Non couvert : la mort « entre écriture et trace » est simulée par une exception non interceptable (le `kill` réel ne
porte que sur le verrou) ; volume mesuré sur les articles seulement ; pas de mesure avec un réseau entre
l'application et la base.

## Partie 3 : écran
Base : `origin/main`, commit `1580887` (la partie 2 y est fusionnée). Branche : `feature/h4-ecran`.

Livré : `web/src/features/imports/` (modèle, téléversement, colonnes, aperçu, confirmation, suivi, résultat, reprise,
deux rapports CSV, annulation), français et anglais, entrée de menu selon le droit `plateforme.import`.
Tests : `web/tests/imports.test.tsx` (13) ; `web/e2e/imports.spec.ts` (3 parcours, API, PostgreSQL et worker réels,
échec partiel puis reprise, axe, clavier, hors ligne) ; `shell.spec.ts` adapté (14 liens). Comptes de développement
`import-parcours` et `import-clavier` dans `scripts/dev_seed.py`.
Mesure (50 000 lignes, une fois, machine locale) : aperçu 2,4 s, changement de page 0,1 s.

Le suivi n'est pas automatique (ADR-025) : bouton « Actualiser ».

## Déploiement
Après fusion : migrer les entreprises (`python scripts/d7_migrate_tenants.py`), puis redémarrer l'API et le worker.
Sans la migration, les entreprises existantes sont refusées (`tenant_schema_outdated`).
