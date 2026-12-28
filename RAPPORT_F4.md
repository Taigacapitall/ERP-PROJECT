# Rapport F4 — réconciliation des agrégats

**Statut : livrée, non commitée. ADR 051 « proposé », à valider par Josh.**
Base : `origin/main` à `6d6cdb6` (H3 et F3 fusionnées).

## Ce qui est fait
- Tâche nocturne `dashboard.reconcile`, une par entreprise active.
- Comparaison de tous les agrégats à un recalcul indépendant, à la même position du journal.
- Écart : journal et métrique sans donnée d'entreprise, reconstruction, vérification, sans boucle.
- Contrôle en échec ou non exécuté depuis 36 h : visible dans les métriques et les alertes.

Décisions et raisons : `docs/adr/ADR-051.md`. Deux s'écartent du cadrage proposé : contrôle complet chaque nuit
(F4-2) et reconstruction dans la même tâche (F4-3).

## Résultats exécutés (PostgreSQL 16 et SQLite)
| Contrôle | Résultat |
|---|---|
| Tests F4 | 24 réussis, 1 ignoré (variante SQLite du test de concurrence) |
| F4 et briques touchées | voir `verify_f4.sh` |
| Ruff, Mypy (346 fichiers), Core additif | OK |
| Recalcul de contrôle, 100 000 factures et 100 000 paiements | 1,3 s |

Tests F4 : montant faux, ligne manquante, ligne en trop, retard de projection, vente et second worker pendant
la comparaison, écart persistant, erreur de calcul dans F2, facture illisible, panne pendant la reconstruction,
entreprise suspendue ou en maintenance, isolation, aucune donnée dans les journaux, architecture.

## Non fait ou non mesuré
- Suite pytest complète **non lancée** (demandé).
- Contrôles web et Playwright non lancés : aucun fichier web ni navigation modifiés.
- La durée d'une **reconstruction** n'est pas améliorée : F2 a mesuré 101 s pour 10 000 factures. Elle n'a lieu
  qu'en cas d'écart.
- Aucune alerte n'a été envoyée sur un vrai canal (courriel ou webhook).

## Au déploiement
- Appliquer la migration de contrôle **0011** (`deploy/vorpal.sh` le fait à la mise à jour), redémarrer API et worker.
- Pour ne pas attendre la nuit : `python -m vorpal.plateforme.jobs enqueue dashboard.reconcile --company <slug>`.
  Sans cela, les entreprises de plus de 36 h sont signalées « sans contrôle » jusqu'au premier passage.
- L'alerte part seulement si un canal `VORPAL_ALERT_*` est configuré et la surveillance planifiée.

## Fichiers
**Créés (6)**
- `vorpal/plateforme/dashboard/reconcile.py`
- `vorpal/modules/ventes/adapters/persistence/control_totals.py`
- `vorpal/plateforme/control/migrations/versions/0011_reconciliations.py`
- `tests/plateforme/test_f4_reconcile.py`
- `docs/adr/ADR-051.md`
- `RAPPORT_F4.md`

**Modifiés (14)**
- `HANDOFF.md`, `docs/adr/README.md`, `scripts/g5_status.py`
- `vorpal/plateforme/control/models.py`, `vorpal/plateforme/dashboard/projector.py` (ajout de
  `consistent_position`), `vorpal/plateforme/jobs/compose.py`, `vorpal/plateforme/jobs/__main__.py`,
  `vorpal/plateforme/observability/metrics.py`
- tête de migration 0010 → 0011 dans `tests/plateforme/test_{b7_approvals,c4_migrator,c5_operations,control_models,d6_company,g2_migration}.py`
