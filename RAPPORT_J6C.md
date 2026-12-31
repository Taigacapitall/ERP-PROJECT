# Rapport J6c : revérification automatique de la licence

Statut : **partielle**. Base : `origin/main` ac3ccb1. Décisions : amendement J6c de `docs/adr/ADR-059.md`.

## Fait
- `licence_sync` au démarrage, au retour du réseau et sur la fenêtre, après chaque écriture et au clic. Aucun minuteur,
  un seul appel à la fois.
- « Licence valide » après un clic (français et anglais). Serveur injoignable : dernier état gardé.
- Tests : `web/tests/licence.test.tsx`, deux parcours ajoutés à `web/e2e/desktop/desktop.spec.ts`.

## Exécuté dans l'environnement de développement
- typecheck, lint, build, build:desktop : réussis. Vitest : 1049 réussis.
- Playwright bureau (pont et API simulés) : 5 réussis.
- Playwright avec API et PostgreSQL : 50 réussis, 1 échec (`ventes-j1.spec.ts:76`, clic sur la colonne « Dev. »).
  Même échec sur `origin/main` sans ce changement ; cause non analysée.

## Non fait ou non vérifié
- Essai sur la fenêtre native (Windows, WebView2) : le retour sur la fenêtre est seulement simulé.
- cargo clippy et cargo test : non exécutés, aucun code Rust modifié.
- e2e:pwa, e2e:j1, e2e:e6 : non exécutés.

## Limites
- Hors ligne, « Licence valide » porte sur la licence enregistrée : l'interface ne sait pas si le serveur a répondu.
- Le serveur peut mettre 30 s à répercuter un changement d'abonnement.

## À FAIRE AVANT LE PREMIER CLIENT
Faire refuser par le serveur les écritures d'un poste révoqué (reporté par Josh). Pendant l'essai, une création mise
en file a été « envoyée » autour d'une révocation ; l'ordre exact n'est pas établi.
