# Rapport — Brique B7 (séparation des tâches)

Date : 23/12/2026. Statut : livré, à valider. Décisions : `docs/adr/ADR-032.md`.

## Contenu

Nouveaux : `security/approvals.py` (moteur), `api/approval_gate.py`, `api/routes/approvals.py`,
`api/schemas/approvals.py`, migration `0008`, `tests/plateforme/test_b7_approvals.py`.
Modifiés : `control/models.py` (deux tables), `api/modules/ventes.py` (quatre appels entourés de la garde),
`tests/plateforme/d8_flow.py`, quatre tests qui suivent la tête de migration, contrat OpenAPI et types front
régénérés. Ni le Core ni les modules ne sont touchés. Aucune dépendance nouvelle.

**Achats n'a pas de route d'API (I1)** : `achats.approve` se configure et se teste au moteur, mais rien
ne l'applique aujourd'hui à une commande d'achat.

## Résultats

Exécutés par Claude (Python 3.12, PostgreSQL 16, 1 cœur), sur `main` avec C4 fusionnée.

- `ruff check .` propre ; `mypy vorpal` (strict) : 0 erreur sur 300 fichiers ; `vorpal/core` : ajouts seulement.
- Tests B7 : 41 réussis (SQLite et PostgreSQL).
- Suite Python complète, sur la copie où B7 a été appliquée, lancée en quatre lots : **3425 réussis, 8 ignorés,
  0 échec**, environ 11 minutes en tout.
- Front : lint et typecheck propres, 828 tests Vitest réussis.
- `verify_b7.sh` par défaut : tout vert en 2 min 54 s.
- `verify_b7.sh --complet` : la répartition sur plusieurs processus et la détection d'un échec sont vérifiées
  sur un sous-ensemble (`tests/core`, `tests/stock`) ; **le script n'a pas été exécuté en entier**.
- Non exécutés : Python 3.11, Playwright, CI GitHub.

## À savoir avant d'activer une politique

Il n'y a pas encore d'écran : l'utilisateur verrait un refus sans pouvoir demander l'approbation depuis
l'interface. Toutes les politiques sont désactivées par défaut, donc rien ne change à la mise à jour.

## Mise en service

Arrêter l'API et le worker, sauvegarder, passer la base de contrôle en `0008`, redémarrer. Aucune base
d'entreprise ne change de schéma.
