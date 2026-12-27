# RAPPORT F2 — Agrégats Ventes

## Livré
Projecteur Ventes branché dans `default_projectors()`, lectures `daily_totals` et `receivables_aging` (pour F3), ADR-049. Aucune migration, aucune dépendance.

## Vérifié (Claude, base origin/main 0edfdb9, Python 3.12.3, PostgreSQL 16)
- Suite pytest complète, fichier par fichier : 3657 réussis, 10 ignorés.
- `ruff check .` propre ; `mypy vorpal` : 0 erreur, 332 fichiers ; `check_additive_changes.py` : OK.
- Parcours réel : entreprise provisionnée, facture USD et CDF, paiement partiel, worker `run --once`, agrégats exacts.
- Aucun fichier sous `web/` ni `vorpal/core/` modifié (contrôles npm non lancés).

## Mesure (machine de test à 1 cœur, pas le VPS ; factures copiées en SQL)
- 10 000 factures : rattrapage incrémental 56 s ; reconstruction 101 s.

À traiter avant une grosse entreprise : la reconstruction tient une longue transaction. Cause à analyser dans le cadre F1.

## Test existant modifié
`test_f1_jobs.py` : « aucun projecteur, aucune planification » utilise un registre vide au lieu de `default_projectors()`, qui n'est plus vide.

## Constaté hors F2
Avec la Comptabilité active et sans taux de change configuré, une facture en CDF est émise mais son écriture comptable échoue (`AccountingValidationError`, seulement journalisée).

## Non vérifié
Python 3.14, CI avec l'API réelle, base réelle existante, VPS.

## Déploiement
Aucune migration si F1 est déjà appliquée (sinon voir `RAPPORT_F1.md`). Redémarrer l'API et le worker : la première tâche construit les agrégats depuis le journal.
