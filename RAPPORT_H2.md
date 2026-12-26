# RAPPORT H2 — Modèles et correspondance

**Statut : à valider par `verify_h2.sh` chez Josh. Rien n'est commité.**

## Livré
- `vorpal/plateforme/imports/templates.py` et `mapping.py`.
- `GET /api/v1/imports/templates`, `GET /api/v1/imports/templates/{id}?lang=fr|en`, `POST /api/v1/imports/mapping`.
- Contrats stricts, `openapi.full.json` et `schema.d.ts` régénérés.
- Tests : `test_h2_templates.py`, `test_h2_routes.py` ; ajouts à `d8_flow.py` et `test_d8_response_contracts.py`.
- ADR-045. Aucune écriture de données, aucune migration, aucune dépendance, ni Core ni modules modifiés.

## Résultats exécutés (Python 3.12, PostgreSQL 16 en UTF-8)
- Tests liés (`test_h*`, `test_api_*`, contrats D8, C5, architecture, navigation, droits) : 759 réussis.
- `ruff check .` : propre. `mypy vorpal` : 319 fichiers, 0 erreur.
- Non lancé : la suite pytest complète, les tests du front, Python 3.14.

## Écart
- `RAPPORT_H1.md`, cité par HANDOFF et le message de session, est absent de l'archive reçue : le contrat de
  `read_file` a été lu dans le code.

## Pour H3
- Lire la PREMIÈRE feuille d'un classeur (la feuille d'aide du modèle n'est pas importable).
- `propose(template, headers, choices)` rend les positions ; `unmatched` est à reporter.
