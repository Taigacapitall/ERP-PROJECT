# RAPPORT F1 — Cadre de projection

## Livré
`vorpal/plateforme/dashboard/` (contrat, tables, projecteur, tâches), schéma Plateforme v3, migration de contrôle 0010, tâches `dashboard.project` / `dashboard.rebuild`, métriques `vorpal_projection_*`, tests avec projecteur factice (dans `tests/plateforme/f1_helpers.py`).

## Vérifié (Claude, Python 3.12.3, PostgreSQL 16 en UTF-8)
- `ruff check .` propre ; `mypy vorpal` : 0 erreur, 321 fichiers.
- Tests F1 : SQLite et PostgreSQL ; rejeu, désordre, reconstruction = incrémental, processus tué pendant la projection et la reconstruction, 4 workers concurrents, isolation de deux bases.
- Fichiers de tests existants relancés et réussis : persistent_audit, event_store, control_models, g2_migration, g2_handlers, g2_scheduler, g2_worker, c4_migrator, d7_changes, d7_changes_api, c5_operations, c5_support, c7_api, c7_cli_provisioning, c7_service, d3_api, d6_company, d8b_export_xlsx, b7_approvals, g3_backup, g4_restore, g5_observability, architecture, runtime, runtime_postgres, tenancy_postgres, provisioner, api_app.

## Non vérifié
Suite pytest complète, Python 3.14, worker lancé en ligne de commande sur une vraie entreprise, migration d'une base existante réelle.

## Tests existants modifiés
Uniquement des numéros de version attendus : schéma Plateforme 2 → 3 et révision de contrôle 0009 → 0010. Aucun test supprimé.

## À savoir
- **Aucun projecteur en production** (`default_projectors()` est vide) : ni planification ni déclencheur tant que F2 n'en ajoute pas un.
- Pour F2 : le calcul lit les données Ventes par la connexion reçue ; l'implémentation doit vivre hors de la Plateforme (R1/R2) et être injectée dans `default_projectors()` par la composition. Un paiement doit renvoyer en `links` les factures imputées.
- Un changement survenu pendant qu'une tâche tourne peut attendre la planification suivante (5 min au plus).
- Sur SQLite, une requête SQL fausse d'un projecteur est vue comme une panne (lot annulé) et non comme un rejet.
- Une entreprise suspendue n'est pas projetée ; en maintenance, la tâche ne fait rien.

## Déploiement (ordre)
Arrêter API et worker ; migrer la base de contrôle ; `python -m vorpal.plateforme.tenancy.migrator migrate-tenants --sauvegarde-confirmee` (après sauvegarde) ; redémarrer.
Base de contrôle :

    python -c 'import os; from sqlalchemy import create_engine; from vorpal.plateforme.api.bootstrap import normalize_database_url as n; from vorpal.plateforme.control import migrate; migrate.upgrade(create_engine(n(os.environ["VORPAL_CONTROL_DATABASE_URL"])))'
