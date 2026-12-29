# Rapport I4 — Statut DGI (simulateur)

Base : `origin/main` à `6cd11ac`. Branche : `feature/i4-statut-dgi`. Rien n'est commité.

## Livré
Certification, file d'attente, rejets et relance, **en simulation seulement**. Routes `/api/v1/dgi/entries`,
`/api/v1/dgi/submissions`, `/api/v1/dgi/entries/{numéro}/retry`. Écran `/dgi/certification` (fr, en).
Décisions et limites : `docs/adr/ADR-056.md`.

## Activation manuelle, entreprise par entreprise (nouvelle ou existante)
Avec l'environnement de l'API chargé : `python scripts/i4_activer_dgi.py <slug>`, puis redémarrer l'API.
En développement, `dev_seed.py` l'active pour `acme`. Script essayé sur la base e2e.

## Tests existants modifiés
`dgi` devient instanciable et visible : catalogue, provisionnement, dev_seed E3 et `shell.spec.ts` adaptés.
Les tests « module qui exige une fabrique » (runtime, provisionnement, migration) utilisent `DgiModule`.
Le contrôle des chaînes en dur accepte `dgi.fr.ts` et `dgi.en.ts`.

## Non exécuté
Suite pytest complète ; configurations Playwright PWA, E6, J1 et bureau ; CI GitHub.
Les Playwright ont utilisé un Chromium 158 de remplacement, pas celui installé par Playwright.

## Contrôles exécutés
- `verify_i4.sh` sur un clone neuf, après `apply_i4.sh` lancé deux fois : TOUT EST VERT (pytest 384, Vitest 115, PostgreSQL 16, environ 4 minutes).
- pytest élargi (`tests/dgi`, `tests/integration`, plateforme ciblée) : 536 réussis.
- Vitest complet : 958 sur 958.
- `npm run e2e` par lots, API réelle : tous les fichiers réussis, 47 parcours.
- `api:check`, `theme:check`, build web : sans erreur.

## Playwright chez toi (hors `verify_i4.sh`)
Prérequis : PostgreSQL 16 avec une base `vorpal_e2e` de développement, comme dans `.github/workflows/ci.yml`.
Trois terminaux, dans `~/Downloads/vorpal erp`, avec les mêmes variables que la CI (`VORPAL_CONTROL_DATABASE_URL`,
`VORPAL_ADMIN_DATABASE_URL`, `VORPAL_MASTER_KEY`, `VORPAL_API_URL=http://127.0.0.1:8100`, `VORPAL_WEB_PORT=5174`) :

    python scripts/dev_seed.py --init-dev-database
    uvicorn --factory vorpal.plateforme.api.bootstrap:create_app_from_environ --host 127.0.0.1 --port 8100
    cd web && npm run dev
    cd web && npm run e2e

## Git, après VERIFY I4 : TOUT EST VERT

    cd ~/Downloads/"vorpal erp"
    git branch --show-current      # attendu : feature/i4-statut-dgi, sinon ARRÊTE
    git fetch origin
    git log --oneline HEAD..origin/main    # attendu : rien. Sinon, ARRÊTE et suis « Si main a avancé »
    git add -- \
      HANDOFF.md \
      RAPPORT_I4.md \
      docs/adr/ADR-056.md \
      docs/adr/README.md \
      scripts/dev_seed.py \
      scripts/i4_activer_dgi.py \
      tests/plateforme/test_c4_migrator.py \
      tests/plateforme/test_catalog.py \
      tests/plateforme/test_e3_dev_seed.py \
      tests/plateforme/test_i4_dgi.py \
      tests/plateforme/test_provisioner.py \
      tests/plateforme/test_runtime.py \
      vorpal/modules/dgi/api_facade.py \
      vorpal/modules/dgi/simulator.py \
      vorpal/modules/ventes/api_facade.py \
      vorpal/plateforme/api/modules/dgi.py \
      vorpal/plateforme/api/schemas/dgi.py \
      vorpal/plateforme/catalog.py \
      vorpal/plateforme/data/modules_catalog.json \
      vorpal/plateforme/tenancy/provisioner.py \
      web/e2e/dgi.spec.ts \
      web/e2e/shell.spec.ts \
      web/openapi/openapi.full.json \
      web/src/api/schema.d.ts \
      web/src/app/lazy-dgi.ts \
      web/src/app/screens.tsx \
      web/src/features/dgi/DgiScreen.tsx \
      web/src/features/dgi/api.ts \
      web/src/features/dgi/paths.ts \
      web/src/i18n/locales/dgi.en.ts \
      web/src/i18n/locales/dgi.fr.ts \
      web/src/i18n/locales/en.ts \
      web/src/i18n/locales/fr.ts \
      web/tests/dgi.test.tsx \
      web/tests/hardcoded.test.ts
    git status                     # attendu : seulement ces fichiers dans « à valider », sinon ARRÊTE
    git commit -m "feat(dgi): I4 statut DGI en simulateur (ADR-056)"
    git push -u origin feature/i4-statut-dgi

### Si main a avancé
Commite d'abord comme ci-dessus sans pousser, puis `git merge origin/main`. En cas de conflit, ARRÊTE et envoie la
sortie de `git status`. Sinon relance `verify_i4.sh`, `npm run e2e`, puis pousse.

## Fichiers créés
- `RAPPORT_I4.md`
- `docs/adr/ADR-056.md`
- `scripts/i4_activer_dgi.py`
- `tests/plateforme/test_i4_dgi.py`
- `vorpal/modules/dgi/api_facade.py`
- `vorpal/modules/dgi/simulator.py`
- `vorpal/plateforme/api/modules/dgi.py`
- `vorpal/plateforme/api/schemas/dgi.py`
- `web/e2e/dgi.spec.ts`
- `web/src/app/lazy-dgi.ts`
- `web/src/features/dgi/DgiScreen.tsx`
- `web/src/features/dgi/api.ts`
- `web/src/features/dgi/paths.ts`
- `web/src/i18n/locales/dgi.en.ts`
- `web/src/i18n/locales/dgi.fr.ts`
- `web/tests/dgi.test.tsx`

## Fichiers modifiés
- `HANDOFF.md`
- `docs/adr/README.md`
- `scripts/dev_seed.py`
- `tests/plateforme/test_c4_migrator.py`
- `tests/plateforme/test_catalog.py`
- `tests/plateforme/test_e3_dev_seed.py`
- `tests/plateforme/test_provisioner.py`
- `tests/plateforme/test_runtime.py`
- `vorpal/modules/ventes/api_facade.py`
- `vorpal/plateforme/catalog.py`
- `vorpal/plateforme/data/modules_catalog.json`
- `vorpal/plateforme/tenancy/provisioner.py`
- `web/e2e/shell.spec.ts`
- `web/openapi/openapi.full.json`
- `web/src/api/schema.d.ts`
- `web/src/app/screens.tsx`
- `web/src/i18n/locales/en.ts`
- `web/src/i18n/locales/fr.ts`
- `web/tests/hardcoded.test.ts`
