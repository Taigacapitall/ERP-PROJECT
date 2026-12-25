# Rapport E6 — design system et accessibilité

## Non exécuté par Claude ; à valider par `verify_e6.sh`
typecheck, lint, Vitest, build, jetons, axe, clavier, captures. Pas de registre npm à la livraison : les dépendances du projet étaient absentes.
L'accessibilité des écrans réels n'a donc pas été mesurée : axe peut signaler des défauts à corriger.

## Vérifié par Claude
Voir la réponse de livraison (patch idempotent, syntaxe, chaînes en dur).

## Limites
- Les données des parcours E6 sont simulées (`e2e/design/mock.ts`).
- Le composant Filtre et le graphique ne sont utilisés par aucun écran métier pour l'instant.
- Codes d'API sans traduction : `approval_required`, `self_approval_forbidden`, `maintenance`.

## Décisions
`docs/adr/ADR-038.md`.
