# Rapport — Brique C4 (migrations multi-entreprises)

Date : 23/12/2026. Statut : livré, à valider. Décisions et raisons : `docs/adr/ADR-026.md`.

## Contenu

Nouveaux : `tenancy/migrator.py`, `tenancy/maintenance.py`, `api/maintenance_guard.py`, migration `0007`,
`tests/plateforme/test_c4_migrator.py`, ADR-026, ce rapport.
Modifiés (ajouts) : `control/models.py`, `api/deps.py`, `jobs/queue.py`, `docs/adr/README.md`, HANDOFF.
Modifiés (lignes remplacées) : `jobs/worker.py` (`run_once` devient une boucle qui saute les entreprises en
maintenance) ; trois tests qui attendaient la tête `0006` attendent `0007` (aucune assertion retirée).
Ni le Core ni les modules ne sont touchés. Aucune dépendance nouvelle.

## Résultats (exécutés par Claude, Python 3.12, PostgreSQL 16, sur l'archive fournie)

- `ruff check .` : propre. `mypy vorpal` (strict) : 0 erreur sur 295 fichiers.
- `check_additive_changes.py` sur `vorpal/core` : conforme (tag local posé sur l'archive reçue).
- Tests C4 : 38 réussis, PostgreSQL compris.
- Suite complète, lancée en quatre lots : 3384 réussis, 8 ignorés (mesures de performance et cas réservés à un
  moteur), 0 échec.
- **Non exécuté** : Python 3.11, front, Playwright, CI GitHub. Pas de montée en charge avec une API en service
  pendant la migration.

## Mise en service

1. Arrêter l'API et le worker.
2. Sauvegarder la base de contrôle et les bases d'entreprise.
3. Mettre à jour la base de contrôle (0007).
4. `status`, puis `migrate-tenants --sauvegarde-confirmee`.
5. Redémarrer.

Le code C4 sur une base de contrôle restée en 0006 fait échouer les requêtes d'entreprise (colonne absente) ;
`/readyz` le signale.

## À savoir

- Le front ne traduit pas encore le code `maintenance`.
- ADR-026 était le premier numéro libre ; renuméroter s'il était réservé.
- Voir les limites dans l'ADR (migration implicite par `start()`, limite de 6 connexions).
