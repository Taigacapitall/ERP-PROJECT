# RAPPORT E4c : Factures, Impayés, détail, PDF, export (24/12/2026)

## a) Livré
- `web/src/features/ventes/invoices/` (liste, filtres, colonnes, détail, lignes, totaux, actions, export).
- `web/src/features/ventes/unpaid/` (écran et colonnes).
- `web/src/i18n/locales/ventes.{invoices,unpaid}.{fr,en}.ts`.
- `web/tests/ventes/invoices/` (3 fichiers), ADR addendum, ce rapport.

Éditions ancrées (`edits.py`) : `api.ts` (paramètre `onProblem`), `CustomerCombobox.tsx` (prop `limit`), `ListStates.tsx` (`Exclude`), `screens.tsx`, `ventes.fr.ts`, `ventes.en.ts`, `docs/adr/README.md` ; bloc ajouté à `HANDOFF.md`.

## b) Résultats réellement exécutés
| Contrôle | Résultat |
|---|---|
| Transpilation TypeScript (syntaxe seule, sans vérification des types) | 73 fichiers, 0 erreur |
| Détecteur du projet `tests/hardcoded/scan.ts` | 3 violations trouvées puis corrigées ; 179 fichiers, 0 |
| Parité i18n `ventes` FR/EN | 204 clés, identiques |
| `toExportParams` (assertions Node) | conforme |
| Éditions ancrées, appliquées deux fois | idempotentes |

**Non exécuté** (aucun accès réseau, `npm ci` impossible) : `tsc`, ESLint, Vitest (donc aucun des nouveaux tests), build, `api:check`, `theme:check`, `repro`, ruff, mypy, pytest. Rien n'est déclaré vert.

## c) Décisions
Voir `docs/adr/ADR-031-ADDENDUM-E4c.md` (A-01 à A-10).

## d) Écarts avec la maquette 2
- « Exporter » est dans la barre du tableau (composant E7d), pas dans l'en-tête ni le pied.
- Filtres en listes et champs date (comme E4b), pas en pilules.
- Pas de total par ligne dans le détail : le serveur ne le fournit pas.

## e) API publique ajoutée
`InvoicesScreen`, `UnpaidScreen`, `InvoiceDetail`, `InvoiceLines`, `InvoiceTotals`, `invalidateInvoiceData`, `invoiceDetailKey`, `useSummaryState`, `toExportParams`.

## f) À prouver chez Josh
Toute la suite front ; ouverture réelle d'un PDF ; export `.xlsx` ouvert dans Excel ; parcours clavier.

## g) Limites
- **À trancher : les totaux additionnent les avoirs (montant positif), les brouillons et les annulées.** Une note l'indique. Un total « comptable » doit venir du serveur.
- Tests du cahier non écrits : totaux avec `hasMore`, changement d'entreprise, écrans en anglais, cellule en attente, message d'export dans l'écran.
- Les vues enregistrées ne mémorisent pas les filtres de la barre d'actions (comme E4b).
- Le détail ouvert depuis les impayés calcule le retard à la date du jour, pas à la date « au » choisie.
- `display_state` est chargé par un second appel.

## h) Pour E4d
Voir le bloc `E4C` de `HANDOFF.md`.
