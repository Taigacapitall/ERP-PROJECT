# RAPPORT J6 — licence et mises à jour du bureau

Statut : **partielle** (voir « Non fait »). Base : `main` 06f9c4d. Décisions : `docs/adr/ADR-059.md`.

## Exécuté dans l'environnement de développement (après intégration de `main` 06f9c4d)
- Rust 1.97 : 14 tests réussis (6 J4, 7 licence, 1 mise à jour altérée refusée).
- Python avec PostgreSQL : 199 réussis (J6, C7, contrats D8, gardes d'API, navigation E3). ruff, mypy, export OpenAPI : réussis.
- Web : typecheck, lint, 978 tests, api:check, theme:check, build et build:desktop : réussis.
- Playwright bureau : 3 réussis, lancés un par un avec un Chromium de secours.
- Avant la fusion de J3b : passe Python plus large, 42 erreurs dans `test_h3_routes.py` (même erreur vue sur `main`,
  échantillon) ; `check_additive_changes.py --base origin/main` réussi.

## Non fait ou non exécuté
- Installeur Windows, workflow `desktop` et mise à jour réelle entre deux versions : jamais exécutés.
- Aucun essai manuel avec un vrai serveur et l'application ouverte.
- Suite Playwright web et CI avec API réelle : non exécutées. `cargo clippy` : non exécuté.
- Pas de route d'administration pour révoquer : script seulement.

## Déploiement
Aucune migration. Créer les clés et les variables (voir `desktop/README.md`), déployer le serveur avant les postes.
