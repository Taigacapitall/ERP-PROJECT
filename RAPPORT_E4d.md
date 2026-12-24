# RAPPORT E4d : formulaire de facture, parcours J1, clôture (24/12/2026)

## a) Livré
- `web/src/features/ventes/invoices/form/` : `lines.ts`, `draft.ts`, `useInvoiceDraft.ts`, `LinesEditor.tsx`, `InvoiceFormDialog.tsx`.
- `web/src/i18n/locales/ventes.invoice-form.{fr,en}.ts`, `web/src/app/{lazy-ventes.ts,deferred.tsx}`.
- `web/e2e/{ventes-j1.spec.ts,ventes-pages.ts}`, `web/tests/ventes/invoices/{draft.test.ts,form.test.tsx}`.
- Éditions ancrées (`edits.py`) : `FormDialog.tsx` (prop `wide`), `ListStates.tsx`, `ventes.{fr,en}.ts`, `InvoicesScreen.tsx`,
  `screens.tsx`, `dev_seed.py` (7 comptes, remise des abonnements), `.gitignore`, `DEVELOPPEMENT.md`, ADR, `HANDOFF.md`.

## b) Résultats exécutés par Claude (copie du dépôt, PostgreSQL 16, Chromium)
| Contrôle | Résultat |
|---|---|
| `tsc`, ESLint | 0 erreur |
| Vitest complet | 864 réussis, 63 fichiers (850 avant E4d) |
| Playwright complet | 39 réussis (31 existants, 7 J1, 1 blocage) |
| pytest ciblé (API Ventes, contrats D8, résumés E4a, données E2/E3) | 143 réussis |
| `ruff check .`, `mypy --strict vorpal` | propres |
| `theme:check`, `api:check` | à jour |

`verify_e4d.sh` répété sur une copie vierge : TOUT EST VERT en 7 min 6 s (Docker remplacé par un PostgreSQL local, Chromium de substitution).

Non exécuté : pytest complet (aucun fichier de `vorpal/` modifié), `repro`, `check_additive_changes.py` (référence `core-v1` absente de l'archive).

## c) Décisions
`docs/adr/ADR-031-ADDENDUM-E4d.md` (A-01 à A-09).

## d) Bilan E4 : écarts avec la maquette validée
Factures non éditables en ligne ; bouton « Importer Excel » absent ; Client, Solde et Statut viennent des résumés ;
« Exporter » est dans la barre du tableau ; filtres en listes ; pas de total par ligne.
Paquet principal : 832 kB → 634 kB. Résumés : 50 identifiants par appel (contrat E4a). 10 000 lignes : bancs E7b inclus dans Vitest.

## e) API publique ajoutée
`InvoiceFormDialog`, `useInvoiceDraft`, `LineSheet`, `InvoiceDraftBuilder`, `issuesFromServer`, `suggestedDueDate`, `deferred`.

## f) À prouver chez Josh
`verify_e4d.sh` vert ; PDF et `.xlsx` ouverts à l'œil ; collage depuis un vrai Excel.

## g) Limites
- Totaux des factures : décision de Josh toujours attendue (bloc E4C). E4 ne doit pas être déclarée close avant.
- Les erreurs métier 422 sans `errors[].pointer` donnent un message général.
- Paquet principal encore au-dessus de 500 kB.

## h) Pour la suite (E5)
Les écritures restent dans `features/ventes/api.ts` ; `useIntent` porte l'identifiant et la clé d'idempotence.
