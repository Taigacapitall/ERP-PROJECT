# RAPPORT G5 — Observabilité

## Livré
Journaux JSON sans donnée sensible, `/metrics` protégé, `scripts/g5_status.py`, `docs/OBSERVABILITE.md`, ADR-035.
Aucune migration, aucun changement du schéma OpenAPI, `core` et modules intacts.

## Résultats exécutés par Claude (Linux, SQLite, sans PostgreSQL)
`verify_g5.sh` sur une copie neuve : ruff propre ; mypy propre (284 fichiers) ; pytest complet
2505 réussis, 780 ignorés (20 réussites de plus qu’avant G5) ; contrôle d'ajouts seulement conforme.
Démarrage réel avec uvicorn : journaux JSON, aucun secret ni paramètre d'URL.

## Fichiers existants modifiés
settings.py, api/app.py, api/guards.py (route publique et audit), api/deps.py (identifiants internes),
api/bootstrap.py, jobs/__main__.py, pyproject.toml (`prometheus-client==0.22.1`),
tests/plateforme/test_api_middleware.py (une ligne ajoutée à la liste attendue des intergiciels),
docs/adr/README.md, HANDOFF.md.

## Limites
- Non testé avec PostgreSQL ni sur un VPS.
- Alertes testées avec des canaux simulés : aucun vrai courriel ni webhook envoyé. Lancez `--test-alert`.
- Fiche v1.0 partiellement couverte : ni alerte de sauvegarde (G3 absente) ni retard des projections (F absente).
- Le mode `--watch` doit être lancé comme service (à intégrer dans G6).
- Compteurs par processus ; les métriques du worker se limitent à l'état de la file.
- Les messages d'exception sont volontairement absents : le diagnostic se fait par type et pile.
- Le masquage par motifs ne reconnaît pas un nom de client écrit librement dans un message.
- Les ADR 032 à 034 sont réservés aux messages B7, C4 et C5.
