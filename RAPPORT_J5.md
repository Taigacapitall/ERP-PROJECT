# Rapport J5 : moteur de synchronisation

**Statut : brique PARTIELLE.** Base : `origin/main` f8cba02.

## Livré
- Poussée avec `Idempotency-Key`, tirage du flux, reprise : déjà présents (J1, J2), réutilisés.
- Deux pertes de données corrigées, reproduites par un test avant correction :
  1. une création faite avant la fin du premier parcours n'arrivait jamais sur l'appareil ;
  2. une coupure pendant la resynchronisation complète (curseur périmé) laissait les listes vides.
- Contrôle d'intégrité avec réparation, au retour du réseau.
- Simulation à deux postes, 40 graines (58000 à 58039) : pannes réseau, réponses perdues, écritures locales en échec,
  redémarrages, curseur périmé. Convergence, aucun doublon, aucune perte.
- pytest sur la vraie API : réponses perdues et rejeux, aucun doublon (3 graines).

## Non fait (d'où « partielle »)
- Stock par mouvements : I2 n'est pas fusionnée.
- La convergence est prouvée contre un serveur **simulé** ; le client TypeScript n'a pas été joué contre l'API réelle.
- Le branchement « retour du réseau » dans `service.ts` n'a pas de test dédié ; aucun bouton de contrôle manuel.
- La simulation ne couvre ni les impayés, ni les soldes, ni le plafond de 500 lignes, ni le retrait de droits.

## Exécuté par Claude
Vitest complet (1019 réussis), typecheck, lint, build web et bureau, api:check, theme:check,
pytest ciblé (39 réussis, 36 ignorés faute de PostgreSQL ; le test J5 a été lancé dans ce lot),
ruff, mypy, check_additive_changes.

## Non exécuté
PostgreSQL, Playwright, tests Rust (aucun fichier Rust modifié), essai sur deux vrais postes.

## Un test existant modifié
`web/tests/offline/core.test.ts`, « premier parcours » : il attendait qu'une entité inconnue reste absente de la liste.
C'était la perte n° 1.

## Fichiers
Créés : `web/packages/offline-core/src/integrity.ts`, `web/tests/offline/sync-resume.test.ts`,
`web/tests/offline/sync-convergence.test.ts`, `tests/plateforme/test_j5_convergence.py`, `docs/adr/ADR-058.md`,
`RAPPORT_J5.md`.
Modifiés : `offline-core/src/{cache,index,model,sync}.ts`, `web/src/offline/service.ts`,
`web/tests/offline/core.test.ts`, `docs/adr/README.md`, `HANDOFF.md`.
