# Rapport G3 : sauvegardes

## Livré
Service, chiffrement, stockage local et distant, conservation, tâche quotidienne, ligne de commande
(`scripts/g3_backup.py`), export CSV complet, calcul de capacité, alerte (`g5_status`) et métriques.
Décisions : ADR-040. Aucune migration, aucune dépendance Python, `ci.yml` inchangé.

## Résultats exécutés par Claude (Python 3.12, PostgreSQL 16)
- `tests/plateforme` en quatre lots : 2378 réussis, 1 ignoré, 2 échecs dus à l'authentification
  `trust` du cluster de test. Après passage en `scram-sha-256`, `test_tenancy_postgres.py` et G3 : 33 réussis.
- `ruff check .` et `mypy --strict` (`vorpal` et tests G3) : propres. Core : ajouts seulement.
- Non exécuté par Claude, à valider : suite hors `tests/plateforme`, CI, Python 3.11, Docker,
  client PostgreSQL 17 ou plus, vrai stockage distant.

## Limites
- L'export complet se fait en ligne de commande, pas depuis l'écran de l'entreprise (route à prévoir).
- Stockage objet natif absent : le dossier distant doit être monté.
- Base de contrôle non sauvegardée.
- L'arrêt du worker attend la fin du `pg_dump` en cours (délai maximal : 1 h, réglable).
