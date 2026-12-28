"""Brique D8 : parcours qui appelle CHAQUE opération de l'API avec de vraies données.

Il sert deux fois : aux tests de contrat (``test_d8_response_contracts.py`` valide chaque corps contre le
modèle déclaré) et, hors dépôt, à la preuve « aucun comportement modifié » (mêmes corps avant et après).

Les identifiants fournis par le client sont FIXES (UUID canoniques) : deux exécutions du même parcours
rendent les mêmes corps, aux horodatages et aux mots de passe temporaires près (voir ``normalize``).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy.orm import Session

from tests.plateforme.api_world import (
    ADMIN_A,
    MULTI,
    NEW_PASSWORD,
    TEMP,
    World,
    build_app,
    csrf_headers,
    new_client,
)
from tests.plateforme.conftest import GOOD_PASSWORD
from tests.plateforme.d3_world import activate_sales
from vorpal.plateforme.api.modules.ventes import router as ventes_router
from vorpal.plateforme.api.routes import (
    approvals,
    company,
    dashboard,
    imports,
    navigation,
    support,
    users,
)
from vorpal.plateforme.api.routes.import_batches import router as import_batches_router
from vorpal.plateforme.api.routes.import_templates import router as import_templates_router
from vorpal.plateforme.audit.changes import install_change_tracking
from vorpal.plateforme.control.models import Utilisateur

BASE = "/api/v1"


def prepare_world(world: World) -> None:
    """Ventes actif pour acme et beta, contexte démarré et suivi des changements posé (comme D7)."""
    activate_sales(world)
    for company_id in (world.company_a, world.company_b):
        with world.runtime.acquire(company_id) as tenant:
            install_change_tracking(tenant.engine)


def full_app(world: World) -> FastAPI:
    """L'application protégée avec TOUS les routeurs de l'API (comme ``export_openapi_front.py``)."""
    return build_app(
        world, ventes_router, users.router, company.router, navigation.router, imports.router,
        approvals.router, support.router,
        import_templates_router,
        import_batches_router,
        dashboard.router,
    )


def fixed_id(n: int) -> str:
    """UUID canonique minuscule, ni nul ni maximal : un identifiant client déterministe."""
    return f"10000000-0000-4000-8000-{n:012d}"


@dataclass(frozen=True)
class Exchange:
    """Une requête du parcours et sa réponse."""

    method: str
    path: str  # chemin réellement appelé (sans requête)
    response: Response


class Recorder:
    """Un navigateur connecté dont chaque échange est conservé."""

    def __init__(
        self,
        app: FastAPI,
        sink: list[Exchange],
        email: str,
        password: str = GOOD_PASSWORD,
        *,
        entreprise: str | None = None,
    ) -> None:
        self.client: TestClient = new_client(app)
        self._sink = sink
        body: dict[str, Any] = {"email": email, "password": password}
        if entreprise is not None:
            body["entreprise"] = entreprise  # un utilisateur à plusieurs entreprises doit choisir
        response = self.client.post(f"{BASE}/auth/login", json=body)
        assert response.status_code == 200, response.text
        sink.append(Exchange("POST", f"{BASE}/auth/login", response))
        self.csrf: str = response.json()["csrf_token"]

    def call(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        expect: int | None = None,
    ) -> Response:
        merged = {**csrf_headers(self.csrf), **(headers or {})}
        kwargs: dict[str, Any] = {"headers": merged, "params": params}
        if json is not None or method in {"POST", "PUT", "PATCH"}:
            kwargs["json"] = json if json is not None else {}
        response = self.client.request(method, BASE + path, **kwargs)
        self._sink.append(Exchange(method, BASE + path, response))
        if expect is not None:
            assert response.status_code == expect, f"{method} {path} -> {response.status_code} {response.text}"
        return response

    def get(self, path: str, **kw: Any) -> Response:
        return self.call("GET", path, **kw)

    def post(self, path: str, json: Any = None, **kw: Any) -> Response:
        return self.call("POST", path, json=json, **kw)

    def put(self, path: str, json: Any, **kw: Any) -> Response:
        return self.call("PUT", path, json=json, **kw)

    def patch(self, path: str, json: Any, **kw: Any) -> Response:
        return self.call("PATCH", path, json=json, **kw)

    def delete(self, path: str, **kw: Any) -> Response:
        return self.call("DELETE", path, **kw)


def _key(label: str) -> dict[str, str]:
    return {"Idempotency-Key": f"d8-{label}"}


def _if_match(response: Response) -> dict[str, str]:
    return {"If-Match": response.headers["ETag"]}


def _line(price: str, qty: str = "1") -> dict[str, str]:
    return {"designation": "Prestation", "quantity": qty, "unit_price_ht": price, "tax_group": "A"}


def drive_ventes(admin: Recorder) -> None:
    """Clients, devis, commandes, factures, paiements, impayés."""
    customer = admin.post("/customers", {"id": fixed_id(1), "name": "Alpha"}, expect=201).json()
    cid = customer["partner"]["id"]
    admin.post(
        "/customers",
        {
            "id": fixed_id(2),
            "name": "Bêta SARL",
            "nif": "A0000001",
            "rccm": "CD/KIN/RCCM/20-B-0001",
            "address": "Kinshasa",
            "contacts": [{"name": "Awa", "email": "awa@exemple.cd", "phone": "+243800000000", "role": "DAF"}],
            "payment_terms_days": 15,
            "payment_terms_label": "Net 15",
            "preferred_currency": "CDF",
        },
        expect=201,
    )
    admin.get("/customers", expect=200)
    got = admin.get(f"/customers/{cid}", expect=200)
    admin.patch(f"/customers/{cid}", {"address": "Gombe"}, headers=_if_match(got), expect=200)
    current = admin.get(f"/customers/{cid}", expect=200)
    off = admin.post(f"/customers/{cid}/deactivate", headers=_if_match(current), expect=200)
    admin.post(f"/customers/{cid}/reactivate", headers=_if_match(off), expect=200)

    # -- devis ---------------------------------------------------------------------------------
    quote_body = {"customer_id": cid, "valid_until": "2027-01-31", "lines": [_line("50.00", "2")]}
    quote = admin.post("/quotes", {"id": fixed_id(10), **quote_body}, expect=201).json()
    admin.get("/quotes", expect=200)
    admin.get(f"/quotes/{quote['id']}", expect=200)
    admin.post(f"/quotes/{quote['id']}/send", expect=200)
    admin.post(f"/quotes/{quote['id']}/accept", expect=200)
    admin.get(f"/quotes/{quote['id']}/pdf", expect=200)
    admin.post(f"/quotes/{quote['id']}/order", {"id": fixed_id(20)}, headers=_key("quote-order"), expect=201)
    refused = admin.post("/quotes", {"id": fixed_id(11), **quote_body}, expect=201).json()
    admin.post(f"/quotes/{refused['id']}/send", expect=200)
    admin.post(f"/quotes/{refused['id']}/reject", expect=200)

    # -- commandes -----------------------------------------------------------------------------
    order = admin.post(
        "/orders", {"id": fixed_id(21), "customer_id": cid, "lines": [_line("100.00", "3")]}, expect=201
    ).json()
    admin.get("/orders", expect=200)
    admin.get(f"/orders/{order['id']}", expect=200)
    admin.put(f"/orders/{order['id']}/lines", {"lines": [_line("100.00", "4")]}, expect=200)
    admin.put(f"/orders/{order['id']}/deposit", {"percent": "10"}, expect=200)
    admin.post(f"/orders/{order['id']}/confirm", expect=200)
    admin.post(f"/orders/{order['id']}/invoice", {"quantities": None}, headers=_key("order-invoice"), expect=201)
    scrapped = admin.post(
        "/orders", {"id": fixed_id(22), "customer_id": cid, "lines": [_line("10.00")]}, expect=201
    ).json()
    admin.post(f"/orders/{scrapped['id']}/cancel", expect=200)

    # -- factures ------------------------------------------------------------------------------
    drafts = admin.get("/invoices", expect=200).json()["items"]
    from_order = next(i for i in drafts if i["status"] == "DRAFT")
    admin.post(f"/invoices/{from_order['id']}/issue", expect=200)
    admin.get(f"/invoices/{from_order['id']}", expect=200)
    admin.get(f"/invoices/{from_order['id']}/pdf", expect=200)

    def draft(n: int, price: str) -> str:
        body = {"id": fixed_id(n), "customer_id": cid, "due_date": "2027-02-28", "lines": [_line(price)]}
        return str(admin.post("/invoices", body, expect=201).json()["id"])

    removable = draft(30, "5.00")
    admin.delete(f"/invoices/{removable}", expect=204)
    for n, price in ((31, "200.00"), (32, "300.00")):
        admin.post(f"/invoices/{draft(n, price)}/issue", expect=200)
    admin.post(
        f"/invoices/{fixed_id(31)}/credit-notes",
        {"reason": "Retour de marchandise", "lines": [_line("20.00")]},
        headers=_key("credit"),
        expect=201,
    )
    admin.post(f"/invoices/{fixed_id(32)}/cancel", {"reason": "Erreur de saisie"}, expect=200)
    admin.get("/invoices/export.csv", expect=200)
    admin.get("/invoices/export.xlsx", expect=200)

    # -- paiements -----------------------------------------------------------------------------
    open_invoice = draft(33, "150.00")
    admin.post(f"/invoices/{open_invoice}/issue", expect=200)
    admin.post(
        "/payments",
        {"id": fixed_id(40), "customer_id": cid, "amount": "50.00", "currency": "USD", "method": "CASH"},
        headers=_key("payment"),
        expect=201,
    )
    admin.get("/payments", expect=200)
    paid = admin.get(f"/payments/{fixed_id(40)}", expect=200)
    allocated = admin.post(
        f"/payments/{fixed_id(40)}/allocations",
        {"invoice_id": open_invoice, "amount": "30.00"},
        headers=_if_match(paid),
        expect=200,
    )
    admin.post(f"/payments/{fixed_id(40)}/cancel", headers=_if_match(allocated), expect=200)
    admin.get("/unpaid-invoices", expect=200)
    admin.get("/invoice-summaries", params={"id": [open_invoice]}, expect=200)
    admin.get("/tax-groups", expect=200)
    admin.get(f"/customers/{cid}/statement", expect=200)


def drive_errors(admin: Recorder) -> None:
    """Erreurs propres aux opérations (400, 409, 412, 428) : le contrat doit les déclarer et les décrire."""
    cid = fixed_id(1)
    admin.patch(f"/customers/{cid}", {"address": "x"}, expect=428)  # If-Match absent
    admin.patch(f"/customers/{cid}", {"address": "x"}, headers={"If-Match": '"v99"'}, expect=412)  # périmé
    admin.patch(f"/customers/{cid}", {"address": "x"}, headers={"If-Match": "n'importe quoi"}, expect=400)
    body = {"customer_id": cid, "valid_until": "2027-01-31", "lines": [_line("1.00")]}
    admin.post("/quotes", body, headers={"If-Match": '"v1"'}, expect=400)  # if_match_unsupported
    admin.post("/customers", {"id": fixed_id(1), "name": "Doublon"}, expect=409)  # duplicate_id
    admin.get("/customers", params={"cursor": "illisible"}, expect=400)  # invalid_cursor


def drive_approvals(admin: Recorder, owner: Recorder) -> None:
    """B7 : politiques, demande, approbation, rejet, annulation, liste."""
    owner.get("/approval-policies", expect=200)
    rule = {"operation": "ventes.invoice.issue", "seuil": {"amount": "1", "currency": "USD"}}
    owner.put("/approval-policies", {"items": [rule]}, expect=200)
    body = {
        "id": fixed_id(60), "customer_id": fixed_id(1), "due_date": "2027-02-28",
        "lines": [_line("90.00")],
    }
    admin.post("/invoices", body, expect=201)
    ask = {"operation": "ventes.invoice.issue", "target_id": fixed_id(60)}
    first = admin.post("/approvals", ask, expect=201).json()["id"]
    admin.post(f"/approvals/{first}/cancel", expect=200)
    second = admin.post("/approvals", ask, expect=201).json()["id"]
    owner.post(f"/approvals/{second}/reject", expect=200)
    third = admin.post("/approvals", ask, expect=201).json()["id"]
    owner.post(f"/approvals/{third}/approve", expect=200)
    admin.post(f"/invoices/{fixed_id(60)}/issue", expect=200)
    admin.get("/approvals", expect=200)
    owner.put("/approval-policies", {"items": [{"operation": "ventes.invoice.issue"}]}, expect=200)


def drive_platform(owner: Recorder, roles: dict[str, str]) -> None:
    """Utilisateurs, rôles, entreprise, flux de changements."""
    owner.get("/roles", expect=200)
    owner.get("/company", expect=200)
    company = owner.get("/company", expect=200)
    owner.patch("/company", {"adresse": "Avenue de la Paix"}, headers=_if_match(company), expect=200)
    owner.get("/users", expect=200)
    created = owner.post(
        "/users",
        {"email": "nouveau@exemple.cd", "nom": "Nouveau", "role_id": roles["vendeur"]},
        expect=201,
    ).json()
    uid = created["id"]
    one = owner.get(f"/users/{uid}", expect=200)
    changed = owner.put(f"/users/{uid}/role", {"role_id": roles["comptable"]}, headers=_if_match(one), expect=200)
    off = owner.post(f"/users/{uid}/deactivate", headers=_if_match(changed), expect=200)
    on = owner.post(f"/users/{uid}/reactivate", headers=_if_match(off), expect=200)
    owner.post(f"/users/{uid}/reset-password", headers=_if_match(on), expect=200)
    owner.get("/changes", expect=200)
    owner.get("/dashboard", expect=200)
    drive_imports(owner)
    drive_import_templates(owner)
    drive_import_batches(owner)


def drive_import_batches(owner: Recorder) -> None:
    """Zone d'attente (H3) : créer, lister, lire, rapporter, annuler. Aucune écriture métier."""
    path = f"{BASE}/imports/batches"
    response = owner.client.post(
        path, params={"template": "customers"}, files={"file": ("essai.csv", b"Nom;Autre\nA;1\n;2\n")},
        headers=csrf_headers(owner.csrf),
    )
    owner._sink.append(Exchange("POST", path, response))
    assert response.status_code == 201, response.text
    batch = response.json()["id"]
    owner.get("/imports/batches", expect=200)
    owner.get(f"/imports/batches/{batch}", expect=200)
    owner.get(f"/imports/batches/{batch}/lines", expect=200)
    owner.get(f"/imports/batches/{batch}/report.csv", expect=200)
    owner.post(f"/imports/batches/{batch}/cancel", expect=200)


def drive_import_templates(owner: Recorder) -> None:
    """Modèles et correspondance (H2) : le module Ventes est actif, rien n'est écrit."""
    owner.get("/imports/templates", expect=200)
    owner.get("/imports/templates/customers", expect=200)
    body = {"template": "customers", "headers": ["Nom", "Nom", "Autre"], "choices": {"nif": 2}}
    owner.post("/imports/mapping", json=body, expect=200)


def drive_imports(owner: Recorder) -> None:
    """Analyse d'un fichier (H1) : corps multipart, rien n'est écrit."""
    path = f"{BASE}/imports/inspect"
    response = owner.client.post(
        path, files={"file": ("essai.csv", b"a;b\n1;2\n")}, headers=csrf_headers(owner.csrf)
    )
    owner._sink.append(Exchange("POST", path, response))
    assert response.status_code == 200, response.text


SUPPORT_OPERATOR = "operateur@vorpal.cd"


def drive_support(owner: Recorder, world: World) -> None:
    """Accès de support (C5) : état, interrupteur, octroi, révocation."""
    with Session(world.control) as db:
        db.add(Utilisateur(email=SUPPORT_OPERATOR, nom="Support", operateur_vorpal=True))
        db.commit()
    owner.get("/support", expect=200)
    owner.put("/support/switch", {"autorise": True}, expect=200)
    body = {"beneficiaire": SUPPORT_OPERATOR, "motif": "essai", "duree_secondes": 3600}
    grant = owner.post("/support/grants", body, expect=201).json()
    owner.delete(f"/support/grants/{grant['id']}", expect=200)
    owner.get("/support", expect=200)


def drive_session(app: FastAPI, sink: list[Exchange]) -> None:
    """Connexion, profil, navigation, changement d'entreprise, mot de passe, déconnexion, sondes."""
    multi = Recorder(app, sink, MULTI, entreprise="acme")
    multi.get("/auth/me", expect=200)
    multi.get("/navigation", expect=200)
    switched = multi.post("/auth/company", {"entreprise": "beta"}, expect=200)
    multi.csrf = switched.json()["csrf_token"]  # la session est renouvelée : nouveau jeton CSRF
    multi.post("/auth/logout", expect=204)

    temp = new_client(app)
    temp_response = temp.post(f"{BASE}/auth/login", json={"email": TEMP, "password": _TEMP_PASSWORD[0]})
    assert temp_response.status_code == 200, temp_response.text
    csrf = temp_response.json()["csrf_token"]
    changed = temp.post(
        f"{BASE}/auth/password",
        json={"current_password": _TEMP_PASSWORD[0], "new_password": NEW_PASSWORD},
        headers=csrf_headers(csrf),
    )
    sink.append(Exchange("POST", f"{BASE}/auth/password", changed))
    assert changed.status_code == 204, changed.text

    client = new_client(app)
    for probe in ("/healthz", "/readyz"):
        sink.append(Exchange("GET", probe, client.get(probe)))


_TEMP_PASSWORD: list[str] = [""]


def run_full_flow(
    app: FastAPI,
    world: World,
    *,
    owner_email: str,
    roles: dict[str, str],
    admin_email: str = ADMIN_A,
) -> list[Exchange]:
    """Appelle toutes les opérations ; renvoie la liste des échanges (aucune assertion de contrat ici)."""
    _TEMP_PASSWORD[0] = world.temp_password
    sink: list[Exchange] = []
    admin = Recorder(app, sink, admin_email)
    drive_ventes(admin)
    drive_errors(admin)
    drive_approvals(admin, Recorder(app, sink, owner_email))
    owner = Recorder(app, sink, owner_email)
    drive_platform(owner, roles)
    drive_support(owner, world)
    drive_session(app, sink)
    return sink


_TS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)")


def normalize(value: Any, volatile: Callable[[str], bool] | None = None) -> Any:
    """Rend un corps comparable entre deux exécutions : horodatages, jetons et mots de passe masqués."""
    masked = {"csrf_token", "temporary_password", "request_id", "next_cursor"}
    if isinstance(value, dict):
        return {k: ("<masque>" if k in masked and v else normalize(v, volatile)) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize(v, volatile) for v in value]
    if isinstance(value, str):
        return _TS.sub("<ts>", value)
    return value
