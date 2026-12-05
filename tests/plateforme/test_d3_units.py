"""D3 / Plateforme : briques pures (curseur signe, filtres, If-Match, encodage) et bail d'idempotence."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.core.contracts.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from vorpal.modules.ventes.ports import queries as ventes_queries
from vorpal.plateforme.api.concurrency import etag_for, parse_if_match
from vorpal.plateforme.api.encoding import decimal_str, iso_utc, jsonable, parse_client_uuid
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.idempotency import (
    Claim,
    IdempotencyStore,
    StoredResponse,
    request_fingerprint,
)
from vorpal.plateforme.api.pagination import (
    CursorCodec,
    derive_cursor_key,
    effective_sort,
    query_fingerprint,
)
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.security.secrets import KeyRing

KEY = b"k" * 32


# ------------------------------------------------------------------ constantes partagees avec Ventes
def test_page_bounds_match_the_core_and_the_sales_module() -> None:
    assert (DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE) == (50, 200)
    assert (ventes_queries.DEFAULT_LIMIT, ventes_queries.MAX_LIMIT) == (50, 200)


# ------------------------------------------------------------------ curseur
def _enc(codec: CursorCodec) -> str:
    return codec.encode(entreprise_id="E1", resource="customers", query_hash="h", key=["dupont", "id-1"])


def test_cursor_roundtrip_with_typed_values() -> None:
    codec = CursorCodec(KEY)
    moment = datetime(2026, 12, 4, 9, 30, 15, 123456, tzinfo=UTC)
    token = codec.encode(
        entreprise_id="E1", resource="r", query_hash="h", key=[date(2026, 12, 1), moment, True, "texte \u00e9"]
    )
    got = codec.decode(
        token, entreprise_id="E1", resource="r", query_hash="h", kinds=["date", "datetime", "bool", "string"]
    )
    assert got == [date(2026, 12, 1), moment, True, "texte \u00e9"]


@pytest.mark.parametrize(
    ("entreprise_id", "resource", "query_hash"),
    [("E2", "customers", "h"), ("E1", "invoices", "h"), ("E1", "customers", "autre")],
)
def test_cursor_is_bound_to_company_resource_and_query(entreprise_id: str, resource: str, query_hash: str) -> None:
    codec = CursorCodec(KEY)
    token = _enc(codec)
    with pytest.raises(ApiError) as err:
        codec.decode(
            token, entreprise_id=entreprise_id, resource=resource, query_hash=query_hash, kinds=["string", "id"]
        )
    assert err.value.status == 400 and err.value.code == "invalid_cursor"


def test_cursor_rejects_wrong_key_wrong_arity_and_wrong_types() -> None:
    codec = CursorCodec(KEY)
    token = _enc(codec)
    base = {"entreprise_id": "E1", "resource": "customers", "query_hash": "h"}
    with pytest.raises(ApiError):
        CursorCodec(b"z" * 32).decode(token, kinds=["string", "id"], **base)
    with pytest.raises(ApiError):
        codec.decode(token, kinds=["string"], **base)
    with pytest.raises(ApiError):
        codec.decode(token, kinds=["date", "id"], **base)  # chaine non date
    with pytest.raises(ApiError):
        codec.decode(token, kinds=["bool", "id"], **base)


def test_cursor_with_a_validly_signed_but_unexpected_payload_is_refused() -> None:
    """Meme avec la bonne cle, un contenu hors contrat est refuse (defense en profondeur)."""
    codec = CursorCodec(KEY)
    import base64
    import hashlib
    import hmac

    def sign(payload: object) -> str:
        body = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
        mac = base64.urlsafe_b64encode(hmac.new(KEY, body.encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
        return f"{body}.{mac}"

    payloads: list[object] = [
        [],
        {"v": 1},
        {"v": 2, "e": "E1", "r": "r", "q": "h", "k": ["x"]},
        {"v": 1, "e": "E1", "r": "r", "q": "h", "k": "x"},
        {"v": 1, "e": "E1", "r": "r", "q": "h", "k": [1]},
    ]
    for payload in payloads:
        with pytest.raises(ApiError):
            codec.decode(sign(payload), entreprise_id="E1", resource="r", query_hash="h", kinds=["string"])


def test_short_cursor_key_is_refused() -> None:
    with pytest.raises(ValueError, match="32"):
        CursorCodec(b"court")


def test_cursor_key_is_derived_from_the_master_key_and_is_stable() -> None:
    ring = KeyRing({"k1": b"\x07" * 32}, "k1")
    other = KeyRing({"k1": b"\x08" * 32}, "k1")
    assert derive_cursor_key(ring) == derive_cursor_key(ring) and len(derive_cursor_key(ring)) == 32
    assert derive_cursor_key(ring) != derive_cursor_key(other) and derive_cursor_key(ring) != b"\x07" * 32


def test_effective_sort_appends_id_once() -> None:
    assert effective_sort([("name", False)], []) == [("name", False), ("id", False)]
    assert effective_sort([("name", False)], [("id", True)]) == [("id", True)]
    assert effective_sort([("name", False)], [("updated_at", True)]) == [("updated_at", True), ("id", True)]


def test_query_fingerprint_depends_on_sort_and_filters_but_not_filter_order() -> None:
    a = query_fingerprint([("name", False)], [("nif", "eq", "1"), ("is_active", "eq", True)])
    b = query_fingerprint([("name", False)], [("is_active", "eq", True), ("nif", "eq", "1")])
    assert a == b
    assert a != query_fingerprint([("name", True)], [("nif", "eq", "1"), ("is_active", "eq", True)])
    assert a != query_fingerprint([("name", False)], [("nif", "eq", "2"), ("is_active", "eq", True)])


# ------------------------------------------------------------------ If-Match / ETag
def test_etag_format_and_parsing() -> None:
    assert etag_for(3) == '"v3"' and parse_if_match('"v3"', required=True) == 3
    assert parse_if_match(None, required=False) is None and parse_if_match("*", required=True) is None
    with pytest.raises(ValueError, match="1"):
        etag_for(0)
    with pytest.raises(ApiError) as err:
        parse_if_match("  ", required=True)
    assert err.value.status == 428


# ------------------------------------------------------------------ encodage
def test_decimal_and_datetime_encoding() -> None:
    assert decimal_str(Decimal("1E+3")) == "1000" and decimal_str(Decimal("0.10")) == "0.10"
    assert iso_utc(datetime(2026, 12, 4, 9, 0, tzinfo=UTC)) == "2026-12-04T09:00:00Z"
    with pytest.raises(ValueError, match="fuseau"):
        iso_utc(datetime(2026, 12, 4, 9, 0))
    assert jsonable({"d": Decimal("1.50"), "t": (date(2026, 1, 2),)}) == {"d": "1.50", "t": ["2026-01-02"]}
    with pytest.raises(TypeError):
        jsonable(object())


def test_client_uuid_validation() -> None:
    good = str(uuid.uuid4())
    assert parse_client_uuid(good) == good
    for bad in (good.upper(), good.replace("-", ""), "x", "", None, 5, str(uuid.UUID(int=0)), str(uuid.UUID(int=(1 << 128) - 1)), good + " "):
        with pytest.raises(ApiError) as err:
            parse_client_uuid(bad)
        assert err.value.status == 422 and err.value.code == "invalid_uuid"


# ------------------------------------------------------------------ empreinte de requete
def test_request_fingerprint_is_canonical_and_discriminating() -> None:
    a = request_fingerprint("POST", "/p", "", "u1", b'{"a":1,"b":2}')
    assert a == request_fingerprint("post", "/p", "", "u1", b'{ "b": 2, "a": 1 }')
    for other in (
        request_fingerprint("PUT", "/p", "", "u1", b'{"a":1,"b":2}'),
        request_fingerprint("POST", "/q", "", "u1", b'{"a":1,"b":2}'),
        request_fingerprint("POST", "/p", "x=1", "u1", b'{"a":1,"b":2}'),
        request_fingerprint("POST", "/p", "", "u2", b'{"a":1,"b":2}'),
        request_fingerprint("POST", "/p", "", "u1", b'{"a":1,"b":3}'),
    ):
        assert other != a
    assert request_fingerprint("POST", "/pq", "", "u", b"") != request_fingerprint("POST", "/p", "q", "u", b"")


# ------------------------------------------------------------------ bail d'idempotence (horloge maitrisee)
class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def company(migrated: Engine) -> str:
    with Session(migrated) as db:
        entreprise = Entreprise(slug="idem", nom="Idem", statut="active", modules_actifs=[])
        db.add(entreprise)
        db.commit()
        return entreprise.id


def test_in_progress_key_is_blocked_then_taken_over_after_the_lease(migrated: Engine, company: str) -> None:
    clock = Clock()
    store = IdempotencyStore(migrated, lease=timedelta(seconds=60), clock=clock)
    first = store.begin(entreprise_id=company, user_id="u", key="k", fingerprint="f")
    assert isinstance(first, Claim)
    clock.now += timedelta(seconds=59)
    with pytest.raises(ApiError) as err:
        store.begin(entreprise_id=company, user_id="u", key="k", fingerprint="f")
    assert err.value.status == 409 and err.value.code == "idempotency_in_progress"
    clock.now += timedelta(seconds=2)  # bail expire : reservation orpheline (crash)
    assert isinstance(store.begin(entreprise_id=company, user_id="u", key="k", fingerprint="f"), Claim)


def test_completed_key_replays_then_expires_after_the_ttl(migrated: Engine, company: str) -> None:
    clock = Clock()
    store = IdempotencyStore(migrated, ttl=timedelta(hours=24), clock=clock)
    claim = store.begin(entreprise_id=company, user_id="u", key="k", fingerprint="f")
    assert isinstance(claim, Claim)
    store.complete(claim, StoredResponse(201, {"id": "x"}, {"ETag": '"v1"', "X-Secret": "ne-pas-rejouer"}))
    replay = store.begin(entreprise_id=company, user_id="u", key="k", fingerprint="f")
    assert isinstance(replay, StoredResponse) and replay.status == 201 and replay.body == {"id": "x"}
    assert dict(replay.headers) == {"ETag": '"v1"'}  # seuls les en-tetes autorises sont rejoues
    with pytest.raises(ApiError) as err:
        store.begin(entreprise_id=company, user_id="u", key="k", fingerprint="autre")
    assert err.value.code == "idempotency_key_reuse"
    clock.now += timedelta(hours=25)
    assert isinstance(store.begin(entreprise_id=company, user_id="u", key="k", fingerprint="autre"), Claim)


def test_release_frees_the_key_but_never_a_completed_one(migrated: Engine, company: str) -> None:
    store = IdempotencyStore(migrated)
    claim = store.begin(entreprise_id=company, user_id="u", key="k", fingerprint="f")
    assert isinstance(claim, Claim)
    store.release(claim)
    again = store.begin(entreprise_id=company, user_id="u", key="k", fingerprint="f")
    assert isinstance(again, Claim)
    store.complete(again, StoredResponse(201, {}, {}))
    store.release(again)  # sans effet : une reponse enregistree est conservee
    assert isinstance(store.begin(entreprise_id=company, user_id="u", key="k", fingerprint="f"), StoredResponse)


def test_keys_are_scoped_by_user() -> None:
    assert IdempotencyStore.scoped_key("u1", "k") != IdempotencyStore.scoped_key("u2", "k")
    assert len(IdempotencyStore.scoped_key("u1", "k")) == 64
