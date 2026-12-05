"""Pagination par curseur (D3, cahier v1.1 §5.5) : 50 par defaut, 200 au maximum, curseur signe.

Mecanisme : pagination par cle (keyset). Le curseur contient la cle (valeurs de tri + identifiant) du
dernier element servi ; la page suivante est « les elements strictement apres cette cle » dans l'ordre
du tri. Il est signe (HMAC-SHA256) et lie a l'entreprise, a la ressource, au tri et aux filtres : un curseur
falsifie, rejoue dans une autre entreprise, sur une autre liste ou avec d'autres filtres est refuse.

Limites de stabilite (a connaitre) :
- un element insere AVANT le curseur n'apparait pas dans la suite du parcours (il n'y a ni doublon ni trou
  pour les elements deja servis ou a venir) ;
- un element dont la cle de tri change pendant le parcours peut etre servi deux fois ou ne pas l'etre ;
  trier sur `updated_at` expose a ce cas, trier sur une colonne immuable (date de facture, id) non ;
- aucun total n'est calcule (un COUNT sur 100 000 lignes coute plus cher que la page).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Protocol

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from vorpal.core.contracts.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from vorpal.plateforme.api.concurrency import etag_for
from vorpal.plateforme.api.encoding import iso_utc
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.security.secrets import KeyRing

Scalar = str | bool | date | datetime
FilterValue = Scalar | tuple[str, ...]

KIND_ID = "id"
KIND_STRING = "string"
KIND_ENUM = "enum"
KIND_DATE = "date"
KIND_DATETIME = "datetime"
KIND_BOOL = "bool"

_ID = "id"
_VERSION = 1


class FieldLike(Protocol):
    """Champ interrogeable decrit par un module (typage structurel : la Plateforme n'importe pas les modules)."""

    @property
    def name(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def ops(self) -> frozenset[str]: ...
    @property
    def sortable(self) -> bool: ...
    @property
    def choices(self) -> tuple[str, ...]: ...


class MetaLike(Protocol):
    @property
    def version(self) -> int: ...
    @property
    def updated_at(self) -> datetime: ...
    @property
    def deleted_at(self) -> datetime | None: ...


class VersionedLike(Protocol):
    @property
    def entity(self) -> Any: ...
    @property
    def meta(self) -> MetaLike: ...


class ListedLike(Protocol):
    @property
    def versioned(self) -> VersionedLike: ...
    @property
    def key(self) -> tuple[Any, ...]: ...


class ListResultLike(Protocol):
    @property
    def items(self) -> Sequence[ListedLike]: ...
    @property
    def has_more(self) -> bool: ...


class ListPort(Protocol):
    """Lecture paginee d'une ressource d'un module."""

    resource: str
    default_sort: tuple[tuple[str, bool], ...]

    def fields(self) -> Mapping[str, FieldLike]: ...

    def list(
        self,
        *,
        limit: int,
        sort: Sequence[tuple[str, bool]] = ...,
        filters: Sequence[tuple[str, str, Any]] = ...,
        after: Sequence[Any] | None = ...,
        include_deleted: bool = ...,
    ) -> ListResultLike: ...


def invalid_cursor() -> ApiError:
    return ApiError(400, "invalid_cursor", "Curseur invalide ou expire : repartez de la premiere page.")


def derive_cursor_key(keyring: KeyRing) -> bytes:
    """Cle de signature des curseurs, derivee (HKDF-SHA256) de la cle maitre courante.

    Une rotation de la cle maitre invalide les curseurs en cours (ils sont ephemeres : le client repart
    de la premiere page).
    """
    master = keyring.get(keyring.current)
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"vorpal-cursor-v1").derive(master)


def random_cursor_key() -> bytes:
    """Cle par defaut d'un processus (curseurs invalides au redemarrage ; a remplacer en production)."""
    return secrets.token_bytes(32)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _encode_key_value(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, datetime):
        return iso_utc(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return value
    raise TypeError(f"Valeur de cle de curseur non supportee : {type(value).__name__}.")


def _decode_key_value(kind: str, raw: Any) -> Scalar:
    if kind == KIND_BOOL and isinstance(raw, bool):
        return raw
    if kind in (KIND_ID, KIND_STRING, KIND_ENUM) and isinstance(raw, str):
        return raw
    if kind == KIND_DATE and isinstance(raw, str):
        return parse_date(raw)
    if kind == KIND_DATETIME and isinstance(raw, str):
        return parse_datetime(raw)
    raise invalid_cursor()


def parse_date(raw: str) -> date:
    if len(raw) != 10:
        raise ValueError("date")
    return date.fromisoformat(raw)


def parse_datetime(raw: str) -> datetime:
    parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("datetime sans fuseau")
    return parsed.astimezone(UTC)


class CursorCodec:
    """Encode et verifie les curseurs signes."""

    def __init__(self, key: bytes) -> None:
        if len(key) < 32:
            raise ValueError("La cle de curseur doit faire au moins 32 octets.")
        self._key = key

    def _mac(self, body: str) -> str:
        return _b64(hmac.new(self._key, body.encode("ascii"), hashlib.sha256).digest())

    def encode(self, *, entreprise_id: str, resource: str, query_hash: str, key: Sequence[Any]) -> str:
        payload = {
            "v": _VERSION,
            "e": entreprise_id,
            "r": resource,
            "q": query_hash,
            "k": [_encode_key_value(v) for v in key],
        }
        body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        return f"{body}.{self._mac(body)}"

    def decode(
        self, token: str, *, entreprise_id: str, resource: str, query_hash: str, kinds: Sequence[str]
    ) -> list[Scalar]:
        try:
            body, mac = token.split(".")
            if not hmac.compare_digest(mac, self._mac(body)):
                raise invalid_cursor()
            payload = json.loads(_unb64(body))
            if (
                payload["v"] != _VERSION
                or payload["e"] != entreprise_id
                or payload["r"] != resource
                or payload["q"] != query_hash
            ):
                raise invalid_cursor()
            raw_key = payload["k"]
            if not isinstance(raw_key, list) or len(raw_key) != len(kinds):
                raise invalid_cursor()
            return [_decode_key_value(kind, value) for kind, value in zip(kinds, raw_key, strict=True)]
        except ApiError:
            raise
        except (ValueError, KeyError, TypeError, binascii.Error, UnicodeError):
            raise invalid_cursor() from None


@dataclass(frozen=True)
class ListQuery:
    """Requete de liste validee (parametres HTTP deja convertis en types)."""

    limit: int
    cursor: str | None
    sort: tuple[tuple[str, bool], ...]
    filters: tuple[tuple[str, str, FilterValue], ...]


def effective_sort(port_default: Sequence[tuple[str, bool]], sort: Sequence[tuple[str, bool]]) -> list[tuple[str, bool]]:
    """Tri reellement applique : tri demande (ou par defaut) + identifiant en departage (regle du port).

    Le departage par `id` suit le sens du dernier critere, pour qu'un index (colonne, id) parcouru dans un
    sens ou dans l'autre serve l'ordre complet sans tri en memoire.
    """
    terms = list(sort) if sort else list(port_default)
    if all(name != _ID for name, _ in terms):
        terms.append((_ID, terms[-1][1]))  # meme sens que le dernier critere : un seul index sert les deux
    return terms


def query_fingerprint(sort: Sequence[tuple[str, bool]], filters: Sequence[tuple[str, str, FilterValue]]) -> str:
    """Empreinte du tri et des filtres : le curseur n'est valable que pour la meme requete."""
    canonical = json.dumps(
        {
            "s": [[n, d] for n, d in sort],
            "f": sorted([n, o, _fp_value(v)] for n, o, v in filters),
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def _fp_value(value: FilterValue) -> Any:
    if isinstance(value, tuple):
        return list(value)
    return _encode_key_value(value)


def paginate(
    port: ListPort,
    query: ListQuery,
    *,
    codec: CursorCodec,
    entreprise_id: str,
    serialize: Callable[[Any], Mapping[str, Any]],
) -> dict[str, Any]:
    """Une page JSON `{items, next_cursor, has_more}` ; chaque element porte `version`, `etag`, `updated_at`."""
    fields = port.fields()
    terms = effective_sort(port.default_sort, query.sort)
    fingerprint = query_fingerprint(terms, query.filters)
    after: list[Scalar] | None = None
    if query.cursor is not None:
        kinds = [fields[name].kind for name, _ in terms]
        after = codec.decode(
            query.cursor, entreprise_id=entreprise_id, resource=port.resource, query_hash=fingerprint, kinds=kinds
        )
    result = port.list(
        limit=query.limit,
        sort=[(n, d) for n, d in query.sort],
        filters=query.filters,
        after=after,
    )
    items: list[dict[str, Any]] = []
    for listed in result.items:
        meta = listed.versioned.meta
        item = dict(serialize(listed.versioned.entity))
        item["version"] = meta.version
        item["etag"] = etag_for(meta.version)
        item["updated_at"] = iso_utc(meta.updated_at)
        items.append(item)
    next_cursor: str | None = None
    if result.has_more and result.items:
        next_cursor = codec.encode(
            entreprise_id=entreprise_id, resource=port.resource, query_hash=fingerprint, key=result.items[-1].key
        )
    return {"items": items, "next_cursor": next_cursor, "has_more": result.has_more}


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "CursorCodec",
    "FilterValue",
    "ListPort",
    "ListQuery",
    "derive_cursor_key",
    "effective_sort",
    "invalid_cursor",
    "paginate",
    "parse_date",
    "parse_datetime",
    "query_fingerprint",
    "random_cursor_key",
]
