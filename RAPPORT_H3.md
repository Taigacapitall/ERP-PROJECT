# Rapport H3 — validation et aperçu d'un import

**Statut : livrée, non commitée. ADR 052 « proposé », à valider par Josh.**
Base : `origin/main` à `9064c74` (F2 fusionnée, PR #56).

## Ce qui est fait

- Zone d'attente dans la base de chaque entreprise : lots et lignes (schéma `plateforme` version 4).
- Contrôle des champs obligatoires, formats, devise, doublons (dans le fichier et contre l'existant).
- Erreurs et avertissements par ligne, avec des codes stables. Rapport CSV protégé contre les formules.
- Mode « ajouter seulement » (par défaut) et « mettre à jour » avec les différences avant/après.
- Colonnes non reconnues listées. Annulation, expiration (24 h), purge par la tâche `imports.purge`.
- Six routes sous `/api/v1/imports/batches`. Aucune écriture métier, aucun écran.

## Décisions

Les décisions H3-1 à H3-12 et leurs raisons sont dans `docs/adr/ADR-052.md`. Les principales :

- Clé de doublon : le **code**. Client sans code : le **NIF** seul. Un nom identique n'entraîne jamais de mise à jour.
- Une clé répétée dans le fichier : toutes les lignes concernées sont rejetées.
- Cellule vide en mise à jour : la valeur existante est conservée.
- Droits demandés : `plateforme.import` **et** `<module>.view`.
- Nombres : virgule ou point ; « 1.234,5 », signe et exposant refusés.
- Cinq lots ouverts au plus par entreprise ; un aperçu à la fois par processus.

## Résultats exécutés

| Contrôle | Résultat |
|---|---|
| `verify_h3.sh` sur un clone neuf de `main` | TOUT EST VERT : 662 tests, 436 s |
| F1 et F2 après réalignement | 32 réussis |
| Ruff | aucun défaut |
| Mypy (`vorpal`, 343 fichiers) | aucun défaut |
| Core : ajouts seulement | OK |
| Tests ciblés après corrections, PostgreSQL 16 UTF-8 | 408 réussis, 2 ignorés |
| Web : OpenAPI, types, typage, lint, thème, build | OK |
| Web : vitest | 944 réussis |
| Playwright `npm run e2e` | **41 réussis, 1 échec** (voir ci-dessous) |
| Suite pytest complète | lancée **avant** les dernières corrections : 3 736 réussis, 9 échecs, 10 ignorés |

Les 9 échecs de la suite complète : 6 attendaient encore le schéma en version 3 (tests adaptés), 3 venaient de la
configuration PostgreSQL de ma machine (authentification et fuseau) et échouaient aussi sur `main`. Les 9 passent
après correction. La suite complète **n'a pas été relancée** ensuite.

**Playwright** : `ventes-j1.spec.ts` « liste façon tableur » échoue (l'entrée du menu des colonnes est « hors de la
fenêtre »). Il échoue de la même façon sur `main` sans H3, avec le Chromium de ma machine. Je n'ai pas cherché la
cause et ne sais pas s'il échoue dans ta CI. `e2e:pwa` n'a pas été lancé.

## Mesures (50 000 lignes, existant presque vide)

| Opération | Temps |
|---|---|
| Aperçu CSV | 1,7 à 2,3 s |
| Aperçu XLSX (1,2 Mo) | 7,0 à 7,9 s |
| Page de résultats | 21 à 26 ms |
| Rapport CSV | 1,0 à 1,3 s |
| Annulation | 0,1 s au plus |

## Limites et points non faits

- « Références » : aucun des trois modèles n'a de champ désignant un autre enregistrement. Le contrôle se limite
  aux codes et à la devise.
- Le temps avec un grand existant (des dizaines de milliers d'enregistrements) n'est pas mesuré.
- La fidélité de l'aperçu est prouvée en test avec les services réels ; l'exécution (H4) n'existe pas.
- Pas d'essai avec des fichiers produits par Microsoft Excel.
- Les données du fichier restent en clair dans la base de l'entreprise jusqu'à l'annulation ou la purge.
- La limite de 50 000 lignes compte aussi la feuille d'aide du modèle.

## Au déploiement

Arrêter l'API et le worker, lancer
`python -m vorpal.plateforme.tenancy.migrator migrate-tenants --sauvegarde-confirmee` (après sauvegarde),
puis redémarrer. Sans cette étape, les entreprises existantes sont refusées.

## À savoir

F2 a été fusionnée dans `main` pendant le travail. H3 a été réalignée dessus (aucun conflit hormis l'ajout au
`HANDOFF.md`, aucune collision de version de schéma). Les résultats « suite complète », vitest et Playwright
ci-dessus datent d'avant ce réalignement ; F2 ne modifie pas le web. `verify_h3.sh` et les tests F1/F2 ont été lancés après.

## Fichiers

**Créés (13)**

- `RAPPORT_H3.md`
- `docs/adr/ADR-052.md`
- `tests/plateforme/test_h3_routes.py`
- `tests/plateforme/test_h3_validation.py`
- `vorpal/modules/achats/adapters/persistence/import_reader.py`
- `vorpal/modules/stock/adapters/persistence/import_reader.py`
- `vorpal/modules/ventes/adapters/persistence/import_reader.py`
- `vorpal/plateforme/api/routes/import_batches.py`
- `vorpal/plateforme/api/schemas/import_batches.py`
- `vorpal/plateforme/imports/readers_port.py`
- `vorpal/plateforme/imports/schema.py`
- `vorpal/plateforme/imports/staging.py`
- `vorpal/plateforme/imports/validation.py`

**Modifiés (15)**

- `HANDOFF.md`
- `docs/adr/README.md`
- `tests/plateforme/d8_flow.py`
- `tests/plateforme/test_c4_migrator.py`
- `tests/plateforme/test_d7_changes.py`
- `tests/plateforme/test_d8_response_contracts.py`
- `tests/plateforme/test_g2_handlers.py`
- `tests/plateforme/test_persistent_audit.py`
- `vorpal/modules/achats/module.py`
- `vorpal/modules/stock/module.py`
- `vorpal/modules/ventes/module.py`
- `vorpal/plateforme/audit/schema.py`
- `vorpal/plateforme/jobs/handlers.py`
- `web/openapi/openapi.full.json`
- `web/src/api/schema.d.ts`
