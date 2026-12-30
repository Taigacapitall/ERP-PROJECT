# Rapport J6b (statut : PARTIELLE)

Base : `origin/main` 0a181e8.

## Fait
- Routes d'administration de révocation (droits, audit, isolation), 3 tests pytest.
- Essai `scripts/j6b_essai_serveur.sh` : activation, grâce, expiration, horloge reculée, révocation.
- `cargo clippy -D warnings` corrigé et ajouté au workflow `desktop`.
- Lignes parasites retirées de `HANDOFF.md`.

## Limites de l'essai
Expiration et horloge sont simulées (autre heure passée au code Rust). L'« export » est vérifié par une lecture
autorisée et servie, pas par le téléchargement d'un fichier. L'essai tourne sous Linux, sans l'interface.

## Non fait ou non vérifié
- Workflow `desktop` au vert et installeur Windows.
- Mise à jour réelle entre deux versions sous Windows. Le refus d'un paquet altéré n'est testé qu'au téléchargement.
- Parcours PWA (`npm run e2e:pwa`) non exécutés.
