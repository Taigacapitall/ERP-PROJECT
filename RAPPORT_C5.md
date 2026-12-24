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

## Avec C4
Migration `0008` après la `0007` de C4. Le chemin de support applique le mode maintenance (test dédié).

## Code d'erreur ajouté hors fiche
422 `invalid_operator` : le bénéficiaire n'est pas un opérateur actif.

## À confirmer
1. L'octroi initial est en lecture seule : il ne permet pas l'import prévu par le cahier.
2. En grâce, le propriétaire ne peut pas révoquer par l'API (règle C7 conservée).
3. « Administrateur » du cahier : seul le propriétaire a `plateforme.support`.
