# D3 — Pagination, filtres, idempotence (guide d'utilisation)

Pour écrire une route de liste ou d'écriture (D5 et suivantes). Décisions : `docs/adr/ADR-018.md`.

## Liste paginée
```python
queries = ventes_module.queries            # SalesQueries : customers, payments, invoices
query = parse_list_query(request.query_params.multi_items(), queries.invoices.fields())
page = paginate(queries.invoices, query, codec=CursorCodec(services.cursor_key),
                entreprise_id=access.tenant.entreprise_id, serialize=jsonable)
# -> {"items": [...], "next_cursor": "...", "has_more": bool}
```
Paramètres : `limit` (1–200, 50 par défaut), `cursor`, `sort=-champ,champ`, `filter[champ]=v`, `filter[champ][op]=v`.
Opérateurs : `eq ne in contains startswith gt gte lt lte` (selon le champ). Tout paramètre inconnu : 422.
Chaque élément porte `version`, `etag`, `updated_at`.

Champs (lecture seule, définis par le module : `queries.<liste>.fields()`) :
- clients : `id name nif is_active preferred_currency updated_at` (tri : `id name updated_at`)
- factures : `id number customer_id status invoice_type currency invoice_date due_date updated_at` (tri : `id invoice_date due_date updated_at`)
- paiements : `id customer_id method status currency reference payment_date updated_at` (tri : `id payment_date updated_at`)

## Écriture avec identifiant client, idempotence et ETag
```python
idem = Depends(make_idempotency_dependency(required=True))   # en-tête Idempotency-Key
...
def operation() -> StoredResponse:
    cap = MetaCapture()
    customer = service.create_customer(access.user, name=..., customer_id=parse_client_uuid(body.id), capture=cap)
    return StoredResponse(201, jsonable(customer), {"ETag": etag_for(cap.meta.version)})
return idem.execute(IdempotencyStore(services.control_engine), entreprise_id=..., user_id=..., operation=operation)
```
Modification gardée : `expected = parse_if_match(request.headers.get("If-Match"), required=True)` puis
`service.update_customer(..., expected_version=expected, capture=cap)`. Une version obsolète lève
`VersionConflictError`, rendue en 412 par `errors.py` avec l'`ETag` courant.

## À brancher à la composition de production (P6)
`ApiServices.create(..., cursor_key=derive_cursor_key(keyring))`. Sans cela chaque processus tire une clé
aléatoire : les curseurs deviennent invalides au redémarrage et entre deux processus.

## Migration de l'existant
Ventes : étape 2 appliquée automatiquement à l'ouverture de chaque entreprise (`install`). Retour arrière
manuel et destructif : `downgrade_sync_columns_v2(engine)` puis version du module remise à 1 dans
`vorpal_schema_versions`. Aucune migration de la base de contrôle.
