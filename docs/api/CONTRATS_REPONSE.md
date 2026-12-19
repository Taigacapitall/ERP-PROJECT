# Contrats de réponse de l'API (D8, lot A)

Toutes les réponses JSON de l'OpenAPI complète (`web/openapi/openapi.full.json`) ont un schéma précis et strict.
Les modèles vivent dans `vorpal/plateforme/api/schemas/` ; ils **décrivent** ce que la route renvoie, ils ne le
fabriquent pas (la route rend toujours sa `JSONResponse`).

## Ajouter une réponse typée

1. **Modèle** : dans le module de sa famille (`schemas/<famille>.py`), classe dérivée de `ResponseModel`
   (`extra="forbid"`). Montants `MoneyOut` / `DecimalStr`, dates `IsoDate` / `IsoDateTimeUtc`, énumérations en `Literal`
   (jamais d'import de `vorpal.modules.*`). Un champ nullable est **obligatoire mais nullable** (`str | None`, sans défaut).
2. **Liste** : un élément de liste hérite du modèle de détail et de `VersionStamp` (`version`, `etag`, `updated_at`,
   ajoutés par `paginate`) ; la page est `class XPage(Page[XListItem])`.
3. **Décorateur** : `responses=contract(XOut, status=201, etag=True, location=True, errors=CONFLICT)`.
   Les constantes d'erreurs (`LISTING`, `CONFLICT`, `IF_MATCH_REQUIRED`, `IF_MATCH_OPTIONAL`) sont dans `schemas/declare.py`.
   Route annotée `-> dict[str, Any]` : ajouter `response_model=None`. Fichier : `response_class=Response` et
   `file_contract(...)`. **Jamais `response_model=`** (il re-sérialiserait la réponse).
4. **Test** : ajouter l'appel de la route au parcours `tests/plateforme/d8_flow.py` ; le test de contrat le valide et
   la garde échoue si la route reste sans schéma. Un `Literal` de plus : l'ajouter à
   `test_every_literal_equals_its_domain_enumeration`.
5. **Instantanés** : `python web/tools/export_openapi_front.py` puis `cd web && npm run api`. Conflit sur ces deux
   fichiers : toujours régénérer, jamais fusionner à la main.

## Particularités des formes

- `GET /customers/{id}` renvoie le client **sans** `version` dans le corps (elle est dans l'en-tête `ETag`) ; les
  éléments de `GET /customers` portent `version`, `etag`, `updated_at`.
- `GET /invoices/{id}` renvoie la **vue** (`InvoiceViewOut` : facture + montants calculés) ; les listes, créations,
  émission, avoirs et annulation renvoient la facture (`InvoiceOut`).
- `GET /customers/{id}/statement` : `totals` est indexé par code de devise.
- `POST /users` : `temporary_password` vaut `null` lors d'un rejeu idempotent.
- `fiscal_stamp.counters` : contenu libre (valeurs texte ou entières).
