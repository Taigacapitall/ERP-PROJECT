# D5 — API HTTP du module Ventes

Brique D5 : routes REST du module Ventes au-dessus des gardes D2, des contrats D3 (pagination, filtres,
idempotence, ETag) et des ports de lecture D4. Aucun changement du Core. HANDOFF non modifié.

## Architecture

- `vorpal/plateforme/api/modules/ventes.py` : 38 routes (33 déclarées par décorateur, plus les actions
  `send`/`accept`/`reject` des devis et `confirm`/`cancel` des commandes, enregistrées en boucle). N'importe **aucun** module métier (R1/R2). Il
  appelle `module.api` par typage structurel (`SalesApiPort`).
- `vorpal/modules/ventes/api_facade.py` (`SalesApi`) : façade **additive** côté module. Traduit des types
  simples (chaînes décimales, dates, dictionnaires) en objets du domaine et appelle les services existants.
  Validations de forme uniquement ; aucune règle métier.
- Un test de conformité compare `SalesApiPort` et `SalesApi` (noms et ordre des paramètres).
- Le module est actif par entreprise : chaque garde de route (`ventes.view|create|confirm|admin`) vérifie la
  permission D2 puis `tenant.module("ventes")` → 404 `module_unavailable` sinon. Ce contrôle est résolu
  **avant la validation du corps** : un module désactivé répond 404 même à une requête mal formée (jamais 422).

## Routes et permissions (celles que les services reverifient)

| Permission | Routes |
|---|---|
| `ventes.view` | GET listes et détails, `customers/{id}/statement`, `quotes/{id}/pdf`, `invoices/{id}/pdf`, `invoices/export.csv`, `unpaid-invoices` |
| `ventes.create` | POST/PATCH clients ; POST devis, `send`, `accept`, `reject`, `quotes/{id}/order` ; POST commandes, PUT `lines`/`deposit`, `orders/{id}/invoice` ; POST/DELETE brouillon de facture ; POST paiement, `allocations` |
| `ventes.confirm` | `orders/{id}/confirm`, `orders/{id}/cancel`, `invoices/{id}/issue` |
| `ventes.admin` | `customers/{id}/deactivate`, `reactivate`, `invoices/{id}/cancel`, `credit-notes`, `payments/{id}/cancel` |

## Concurrence et idempotence

| Opération | Idempotency-Key | If-Match |
|---|---|---|
| Créer client / devis / commande / brouillon / transitions | optionnelle | — |
| Paiement, avoir, facturation d'une commande, commande depuis devis | **obligatoire** | — |
| PATCH client, désactiver/réactiver, allouer/annuler un paiement | optionnelle | **obligatoire** (428), 412 + ETag si périmé |
| Supprimer un brouillon de facture | — | optionnel |
| Devis, commandes, émission, avoir, annulation de facture | — | **refusé** (400 `if_match_unsupported`) |

Les services de devis, de commandes, `issue_invoice`, `credit_invoice` et `cancel_invoice` n'ont pas de
garde de version : l'API ne simule aucune garantie. La `version` des devis et commandes est réelle
(incrémentée à chaque sauvegarde, migration v3) et lisible, mais n'est pas vérifiée en écriture.
`invoice_from_order` et `issue_invoice` n'ont pas de capture : la version est relue juste après l'écriture.

## Limites transactionnelles héritées de D3

L'idempotence vit dans la base de contrôle, l'écriture métier dans la base de l'entreprise : pas de
transaction commune. Un plantage entre les deux laisse une clé « en cours » (409 `idempotency_in_progress`,
puis expiration) ; la protection contre le doublon repose alors sur l'identifiant UUID fourni par le client,
la référence de paiement unique ou les quantités restantes d'une commande.

## Exports

- **PDF** : factures et avoirs émis (un brouillon → 409), devis. Document commercial, sans cachet DGI.
  `reportlab` absent → 503 `pdf_unavailable`.
- **CSV** : UTF-8, séparateur `;`. Les cellules texte débutant par `= + - @ TAB CR LF` sont préfixées d'une
  apostrophe (`neutralize_cell`). Maximum 5 000 lignes (sinon 422) : l'export charge les vues en mémoire.

## Persistance (additif)

Migration Ventes v3 : `version`, `updated_at`, `deleted_at` + index sur `ventes_quotes` et `ventes_orders`.
Retour arrière manuel destructif : `downgrade_sync_columns_v3`. Ports `DocumentQueries` (devis, commandes)
avec filtres et tri en SQL.

## Erreurs

404 ressource absente ou d'une autre entreprise (jamais 403 sur une ressource étrangère) ; 409 conflit métier
ou `duplicate_id` ; 412 version périmée ; 422 forme ou règle ; 428 If-Match requis ; 403 permission ou
entreprise suspendue ; 503 PDF indisponible. Codes de domaine stables : `sales_not_found_error`,
`sales_validation_error`, `sales_conflict_error`, `sales_compliance_error`.

- **Module Ventes désactivé** : toute route répond `404 module_unavailable`, avant la validation du corps.
- **`POST /payments` avec un client inconnu (ou d'une autre entreprise)** : `404 sales_not_found_error`, comme
  pour les devis, commandes et factures. La façade vérifie le client avant le service (le service existant
  lèverait une erreur de validation 422 ; il n'est pas modifié).

## Limites connues

- PATCH client : un champ absent ou `null` signifie « inchangé » (le service ne permet pas d'effacer).
- Réponses sérialisées par `jsonable` (schémas de réponse OpenAPI génériques ; corps de requête typés).
- `POST /payments` : une facture inconnue ou d'une autre entreprise dans `allocations` répond encore
  `422 sales_validation_error` (le service ne distingue pas ; aucune donnée d'une autre entreprise n'est exposée).
- `docs/api/openapi.json` n'inclut pas les routes Ventes : `scripts/export_openapi.py` exporte `create_app`
  avec les réglages par défaut, sans routeur (ni authentification D2, ni Ventes). Le fichier reste donc
  inchangé par D5 (`python scripts/export_openapi.py --check` doit réussir). Publier le contrat Ventes dans
  l'instantané suppose de composer les routeurs dans ce script (brique P6/E1).

## Résumés de factures et groupes de taxe (E4a)

`GET /api/v1/invoice-summaries?id=…&id=…&as_of=` (`ventes.view`) : 1 à 50 identifiants distincts
(sinon 422 `invalid_query`), 64 caractères au plus. Les identifiants inconnus, supprimés ou d'une autre
entreprise sont absents. Réponse `{items:[{id, customer_id, customer_name, display_state, label, credited,
paid, net_due, days_overdue}]}`.

`display_state`, première condition vraie : `draft`, `rejected`, `credit_note`, `cancelled`,
`paid` (solde net <= 0), `overdue` (jours de retard > 0), `issued`.

`GET /api/v1/tax-groups` (`ventes.view`) : `{items:[{code, label, vat_rate, is_out_of_scope}]}`.
