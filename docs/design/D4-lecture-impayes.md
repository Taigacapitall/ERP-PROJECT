# D4 — Lecture paginée des impayés (guide d'utilisation)

Décisions : `docs/adr/ADR-019.md`. Même contrat que D3 (`docs/design/D3-pagination-idempotence.md`).

```python
unpaid = ventes_module.unpaid                 # UnpaidQueries (ListQueries[UnpaidInvoice])
query = parse_list_query(request.query_params.multi_items(), unpaid.fields())
page = paginate(unpaid, query, codec=CursorCodec(services.cursor_key),
                entreprise_id=access.tenant.entreprise_id, serialize=jsonable)
```
Chaque élément (`UnpaidInvoice`) : `invoice`, `customer_name`, `credited`, `paid`, `net_due`, `days_overdue`.

Champs : `id number customer_id status currency invoice_date due_date` (tri : `id invoice_date due_date`),
plus les filtres calculés `as_of` (date, `eq`, défaut : aujourd'hui) et `overdue` (booléen, `eq`).
Tri par défaut : `due_date` croissante (le plus en retard d'abord), puis `id`.

Exemples : `filter[overdue]=true` (équivalent de `list_overdue`), `filter[customer_id]=…`, `filter[due_date][lt]=2026-12-01`,
`filter[as_of]=2026-12-31&filter[overdue]=true` (échéances dépassées à fin d'année).

Les montants ne sont ni filtrables ni triables (texte) ; ils sont rendus en chaînes décimales comme ailleurs.
Mesure de performance : `VORPAL_D4_PERF=1 VORPAL_TEST_DATABASE_URL=… python -m pytest -s tests/ventes/adapters/persistence/test_unpaid_perf.py`.
