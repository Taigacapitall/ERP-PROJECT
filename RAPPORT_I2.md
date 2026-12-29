# RAPPORT I2 — Stock (mouvements, inventaire, alertes)

Base : `origin/main` à `0a181e8`. Branche : `feature/i2-stock`. Décisions : `docs/adr/ADR-055.md`.

## Livré
- API `/api/v1/stock/*` : articles, entrepôts, mouvements (entrée, sortie, transfert), inventaires, alertes.
- Écrans `/stock/{articles,mouvements,inventaires,alertes}`, en français et en anglais.
- Verrous ajoutés dans les services existants (ADR-055, points 5 à 7).

## Exécuté dans mon environnement (PostgreSQL 16)
- `ruff check .` et `mypy vorpal` : sans erreur.
- pytest ciblé : 864 réussis (avant l'isolation en schéma du test de concurrence, rejoué ensuite via `verify_i2.sh`).
- Vitest : 1023 réussis. Typage, lint, `api:check`, `theme:check` : passés.
- `npm run e2e`, API réelle : 47 réussis, 1 échec (ci-dessous).

## Échec non résolu
`ventes-j1.spec.ts`, « liste façon tableur … export xlsx » : expiration en attendant un élément stable.
Il échoue de la même façon ici sur `origin/main` sans I2, alors que la CI GitHub de `0a181e8` indique
« E2E (Playwright) : success ». Cause probable : mon environnement. La CI de la branche tranchera.

## Non exécuté
Votre machine, la CI de la branche, les suites `e2e:j1`, `e2e:pwa`, `e2e:e6`, `e2e:desktop`.

## Hors périmètre ou restant
Achats et réceptions (I1), valorisation comptable, widget du tableau de bord, stock hors ligne (attendu par J5).
Voir aussi les limites de l'ADR-055.

## Fichiers

### Créés (20)
- `RAPPORT_I2.md`
- `docs/adr/ADR-055.md`
- `tests/plateforme/test_i2_stock.py`
- `tests/stock/test_i2_concurrency.py`
- `vorpal/modules/stock/adapters/persistence/listing.py`
- `vorpal/modules/stock/api_facade.py`
- `vorpal/plateforme/api/modules/stock.py`
- `vorpal/plateforme/api/schemas/stock.py`
- `web/e2e/stock.spec.ts`
- `web/src/app/lazy-stock.ts`
- `web/src/features/stock/AlertsScreen.tsx`
- `web/src/features/stock/CountsScreen.tsx`
- `web/src/features/stock/ItemsScreen.tsx`
- `web/src/features/stock/MovementsScreen.tsx`
- `web/src/features/stock/api.ts`
- `web/src/features/stock/hooks.ts`
- `web/src/features/stock/paths.ts`
- `web/src/i18n/locales/stock.en.ts`
- `web/src/i18n/locales/stock.fr.ts`
- `web/tests/stock.test.tsx`

### Modifiés (24)
- `scripts/dev_seed.py`
- `tests/plateforme/test_catalog.py`
- `tests/plateforme/test_e3_dev_seed.py`
- `tests/plateforme/test_e3_navigation.py`
- `vorpal/modules/stock/adapters/persistence/sql_repositories.py`
- `vorpal/modules/stock/domain/items.py`
- `vorpal/modules/stock/domain/levels.py`
- `vorpal/modules/stock/domain/warehouses.py`
- `vorpal/modules/stock/module.py`
- `vorpal/modules/stock/ports/repositories.py`
- `vorpal/modules/stock/services/common.py`
- `vorpal/modules/stock/services/inventory.py`
- `vorpal/modules/stock/services/items.py`
- `vorpal/modules/stock/services/warehouses.py`
- `vorpal/plateforme/data/modules_catalog.json`
- `web/e2e/shell.spec.ts`
- `web/openapi/openapi.full.json`
- `web/src/api/schema.d.ts`
- `web/src/app/screens.tsx`
- `web/src/i18n/locales/en.ts`
- `web/src/i18n/locales/fr.ts`
- `web/tests/hardcoded.test.ts`
- `HANDOFF.md`
- `docs/adr/README.md`

## Vérifications longues (à part, pile e2e nécessaire : PostgreSQL et clé maître, comme dans la CI)
```bash
cd "$HOME/Downloads/vorpal erp/web" && npm run e2e
```
