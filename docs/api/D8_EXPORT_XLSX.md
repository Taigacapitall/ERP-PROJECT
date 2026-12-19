# Export `.xlsx` des factures (D8, lot B)

`GET /api/v1/invoices/export.xlsx` rend un classeur Excel des factures. Mêmes droits (`ventes.view`), même
entreprise (issue de la session, R5), **mêmes paramètres et mêmes 14 colonnes que `export.csv`** :
`customer_id`, `status`, `invoice_type`, `unpaid_only`, `date_from`, `date_to`, `as_of`.

## Ce que contient le fichier

Une feuille « Factures », une ligne d'en-têtes (noms techniques du CSV : `numero … jours_retard`), puis une ligne
par facture.

| Colonnes | Cellule | Détail |
|---|---|---|
| `numero`, `type`, `statut`, `client`, `devise` | **texte** | type texte FORCÉ : jamais une formule |
| `date`, `echeance` | **date** | affichage `yyyy-mm-dd` |
| `total_ht`, `total_tva`, `total_ttc`, `avoirs`, `paye`, `solde_net` | **nombre** | affichage `#,##0.00` (n'arrondit pas la valeur stockée) |
| `jours_retard` | **nombre entier** | |

Cellule vide : `total_ht` / `total_tva` d'un avoir sans montant hors taxe.

### Règles qui protègent le tableur

- **Aucune formule, aucune macro, aucun lien externe.** Un texte qui commence par `=`, `+`, `-`, `@`, une
  tabulation ou un espace de tête reste du texte (test sur la balise `<f>` du XML). Les cellules texte reçoivent
  en plus la neutralisation du CSV (préfixe `'`, `neutralize_cell`), **appliquée une seule fois, côté module
  Ventes** : le classeur est fabriqué à partir du CSV de la façade, donc la parité est exacte.
- **Montants exacts.** Un montant est un nombre tant qu'il tient en 15 chiffres significatifs et survit à
  l'aller-retour par un nombre à virgule flottante. Au-delà, il est écrit en **texte exact**
  (`12345678901234567890.12` reste lisible et intact). Excel lui-même ne garde que 15 chiffres.
- **Assainissement du texte.** CR et CRLF deviennent LF (le XML ne conserve pas un CR littéral) ; les caractères de
  contrôle interdits dans un classeur sont retirés.
- Écriture en **mode écriture seule** (mémoire bornée).

## Limites et erreurs

| Cas | Réponse |
|---|---|
| Plus de lignes que le plafond de Ventes (`EXPORT_MAX_ROWS`, **5000** aujourd'hui, partagé avec `export.csv`) | 422 `sales_validation_error` |
| Plus de lignes que le plafond du fabricant (`XLSX_MAX_ROWS`, 50 000) | 422 `xlsx_too_large` |
| `openpyxl` absent (extra `xlsx` non installé) | 503 `xlsx_unavailable` ; le reste de l'API démarre et fonctionne |
| Filtre invalide | 422, comme `export.csv` |
| Sans session / sans droit | 401 `session_required` / 403 `permission_denied` |

`openpyxl` est importé **à la demande** : `pip install "vorpal-business-manager[xlsx]"`. Les extras `plateforme`
et `dev` l'incluent.

## Où est le code

- `vorpal/plateforme/exports/xlsx.py` : fabricant générique (colonnes typées, lignes simples, aucune règle métier).
- `vorpal/plateforme/exports/invoices.py` : les 14 colonnes ; relit le CSV de la façade et type chaque colonne.
- `vorpal/plateforme/api/modules/ventes.py` : la route, déclarée **avant** `/invoices/{invoice_id}`.
- Tests : `tests/plateforme/test_d8b_export_xlsx.py` ; vecteurs de neutralisation partagés avec le front :
  `docs/contrats/neutralisation_formules.json` (jamais de copie locale).
- Mesure : `python scripts/mesure_export_xlsx.py [lignes]` (consignée dans le rapport, sans seuil).

## Non vérifié

L'**ouverture dans Excel** n'a pas été exécutée (aucun Excel disponible) ; les classeurs sont relus avec
`openpyxl` et leur XML est inspecté. Une ouverture avec LibreOffice n'en tiendrait pas lieu.
