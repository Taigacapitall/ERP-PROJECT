# API D6 — profil de l'entreprise et utilisateurs (préfixe /api/v1)

Droits : `plateforme.company` (profil), `plateforme.users` (membres, rôles). Écritures : en-tête CSRF.

| Route | Rôle | Notes |
|---|---|---|
| GET /company | profil + ETag | |
| PATCH /company | modifier nom/nif/rccm/adresse | If-Match obligatoire |
| GET /users | liste paginée | filtres `actif`, `role` ; tris `email`,`nom`,`id` |
| GET /users/{id} | un membre + ETag | |
| POST /users | créer (mot de passe temporaire rendu une fois) | Idempotency-Key facultatif |
| PUT /users/{id}/role | changer le rôle | If-Match obligatoire |
| POST /users/{id}/deactivate, /reactivate | état de l'appartenance | If-Match obligatoire |
| POST /users/{id}/reset-password | mot de passe temporaire | If-Match facultatif ; pas d'Idempotency-Key |
| GET /roles | rôles de l'entreprise, `assignable` | |

Codes : `user_not_found` 404, `role_not_found` 404, `user_exists` 409, `last_owner` 409, `self_change` 409,
`user_shared` 409, `user_disabled` 409, `role_forbidden` 403, `invalid_company_field` 422,
`version_conflict` 412, `precondition_required` 428.
