# Rapport C5 — Accès de support

## Livré
Voir le bloc C5 de `HANDOFF.md` et `docs/adr/ADR-034.md` (décisions S-1 à S-11). Aucun fichier de
`vorpal/core` ni de `vorpal/modules` modifié, aucune dépendance ajoutée.

## Résultats mesurés par Claude (Python 3.12, Node 22, PostgreSQL 16), sur `main` avec C4

| Contrôle | Résultat |
|---|---|
| pytest, suite entière | 3445 réussis, 8 ignorés, 0 échec |

Playwright non exécuté. Les contrôles front et le contrôle ciblé sont lancés par `verify_c5_rapide.sh`.

## Tests existants modifiés
Révision attendue `0007` → `0008` (`test_control_models.py`, `test_d6_company.py`, `test_g2_migration.py`, où un
test est renommé), et `test_c4_migrator.py`. `d8_flow.py` parcourt les quatre nouvelles routes.

## Fusion avec B7
Migration `0009`. Politiques d’approbation fermées au support (test dédié). À confirmer : avec un octroi d’écriture,
le support peut valider une opération dont le créateur est un membre quand seule la règle « créateur distinct » est active.
