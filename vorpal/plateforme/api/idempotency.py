"""Idempotence des ecritures (D3) par l'en-tete `Idempotency-Key`.

Stockage : table `cles_idempotence` de la base de controle (B1), de cle primaire (entreprise, cle) : l'isolation
entre entreprises est donc structurelle, et les cles survivent au redemarrage du serveur.

Cycle d'une cle : (1) une insertion atomique « reserve » la cle (`statut_http` NULL = en cours) ;
(2) apres succes, la reponse (statut, corps, en-tetes utiles) est enregistree ; (3) un rejeu de la meme
requete recoit cette reponse a l'identique (+ `Idempotent-Replayed: true`).
- meme cle, requete differente (methode, chemin, utilisateur ou corps) : 422 `idempotency_key_reuse` ;
- meme cle pendant l'execution de la premiere requete : 409 `idempotency_in_progress` (+ Retry-After) ;
- echec de l'operation : la reservation est retiree, le client peut reessayer (seules les reponses de
  succes sont conservees) ;
- reservation orpheline (crash entre l'ecriture metier et l'enregistrement de la reponse) : reprise
  apres le delai de bail ; l'UUID fourni par le client protege alors contre un doublon de creation.

Limite assumee : la reponse stockee est celle du premier succes ; l'ecriture metier et l'enregistrement de
la cle sont deux transactions (bases differentes : entreprise / controle).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select, update
from sqlalchemy.engine import CursorResult, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.control.models import CleIdempotence

HEADER = "Idempotency-Key"
REPLAYED_HEADER = "Idempotent-Replayed"
_KEY = re.compile(r"^[\x21-\x7e]{1,255}$")  # ASCII imprimable sans espace
#: En-tetes de la reponse d'origine rejoues avec elle.
REPLAYED_HEADERS = ("ETag", "Location")


@dataclass(frozen=True)
class StoredResponse:
    status: int
    body: Any
    headers: Mapping[str, str]


@dataclass(frozen=True)
class Claim:
    entreprise_id: str
    scoped_key: str


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class IdempotencyStore:
    def __init__(
        self,
        engine: Engine,
        *,
        ttl: timedelta = timedelta(hours=24),
        lease: timedelta = timedelta(seconds=60),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._engine = engine
        self._ttl = ttl
        self._lease = lease
        self._clock = clock

    @staticmethod
    def scoped_key(user_id: str, key: str) -> str:
        """La cle est propre a l'utilisateur (deux utilisateurs peuvent choisir la meme cle sans se voir)."""
        return hashlib.sha256(f"{user_id}\x00{key}".encode()).hexdigest()

    def begin(self, *, entreprise_id: str, user_id: str, key: str, fingerprint: str) -> Claim | StoredResponse:
        scoped = self.scoped_key(user_id, key)
        claim = Claim(entreprise_id, scoped)
        for _ in range(3):
            now = self._clock()
            with Session(self._engine) as db:
                db.execute(
                    delete(CleIdempotence).where(
                        CleIdempotence.entreprise_id == entreprise_id,
                        CleIdempotence.cle == scoped,
                        CleIdempotence.expire_le < now,
                    )
                )
                db.add(
                    CleIdempotence(
                        entreprise_id=entreprise_id,
                        cle=scoped,
                        empreinte_requete=fingerprint,
                        cree_le=now,
                        expire_le=now + self._ttl,
                    )
                )
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                else:
                    return claim
            with Session(self._engine) as db:
                row = db.execute(
                    select(CleIdempotence).where(
                        CleIdempotence.entreprise_id == entreprise_id, CleIdempotence.cle == scoped
                    )
                ).scalar_one_or_none()
                if row is None:
                    continue  # retiree entre-temps (echec de l'autre requete) : on retente la reservation
                if row.empreinte_requete != fingerprint:
                    raise ApiError(
                        422,
                        "idempotency_key_reuse",
                        "Cette cle d'idempotence a deja servi pour une requete differente.",
                    )
                if row.statut_http is not None and row.reponse is not None:
                    return StoredResponse(
                        status=row.statut_http,
                        body=row.reponse.get("body"),
                        headers=dict(row.reponse.get("headers", {})),
                    )
                started = _utc(row.cree_le)
                if now - started < self._lease:
                    raise ApiError(
                        409,
                        "idempotency_in_progress",
                        "Une requete avec cette cle est deja en cours d'execution.",
                        headers={"Retry-After": "1"},
                    )
                taken = db.execute(
                    update(CleIdempotence)
                    .where(
                        CleIdempotence.entreprise_id == entreprise_id,
                        CleIdempotence.cle == scoped,
                        CleIdempotence.statut_http.is_(None),
                        CleIdempotence.cree_le == row.cree_le,
                    )
                    .values(cree_le=now, expire_le=now + self._ttl)
                )
                db.commit()
                if isinstance(taken, CursorResult) and taken.rowcount == 1:
                    return claim
        raise ApiError(
            409, "idempotency_in_progress", "Une requete avec cette cle est deja en cours d'execution.",
            headers={"Retry-After": "1"},
        )

    def complete(self, claim: Claim, response: StoredResponse) -> None:
        payload = {
            "body": response.body,
            "headers": {k: v for k, v in response.headers.items() if k in REPLAYED_HEADERS},
        }
        with Session(self._engine) as db:
            db.execute(
                update(CleIdempotence)
                .where(CleIdempotence.entreprise_id == claim.entreprise_id, CleIdempotence.cle == claim.scoped_key)
                .values(statut_http=response.status, reponse=payload)
            )
            db.commit()

    def release(self, claim: Claim) -> None:
        with Session(self._engine) as db:
            db.execute(
                delete(CleIdempotence).where(
                    CleIdempotence.entreprise_id == claim.entreprise_id,
                    CleIdempotence.cle == claim.scoped_key,
                    CleIdempotence.statut_http.is_(None),
                )
            )
            db.commit()


def request_fingerprint(method: str, path: str, query: str, user_id: str, body: bytes) -> str:
    """Empreinte d'une requete : methode, chemin, requete, utilisateur et corps (JSON canonique si possible)."""
    canonical = body
    if body:
        try:
            canonical = json.dumps(json.loads(body), sort_keys=True, separators=(",", ":")).encode("utf-8")
        except ValueError:
            canonical = body
    digest = hashlib.sha256()
    for part in (method.upper().encode(), path.encode(), query.encode(), user_id.encode(), canonical):
        digest.update(len(part).to_bytes(4, "big"))
        digest.update(part)
    return digest.hexdigest()


@dataclass(frozen=True)
class IdempotencyRequest:
    """Cle et empreinte de la requete courante (dependance FastAPI `idempotency_request`)."""

    key: str | None
    method: str
    path: str
    query: str
    body: bytes

    def execute(
        self,
        store: IdempotencyStore,
        *,
        entreprise_id: str,
        user_id: str,
        operation: Callable[[], StoredResponse],
    ) -> JSONResponse:
        """Execute `operation` une seule fois par cle ; rejoue la reponse enregistree sinon."""
        if self.key is None:
            return _to_response(operation())
        fingerprint = request_fingerprint(self.method, self.path, self.query, user_id, self.body)
        claimed = store.begin(entreprise_id=entreprise_id, user_id=user_id, key=self.key, fingerprint=fingerprint)
        if isinstance(claimed, StoredResponse):
            return _to_response(claimed, replayed=True)
        try:
            response = operation()
        except BaseException:
            store.release(claimed)
            raise
        if 200 <= response.status < 300:
            store.complete(claimed, response)
        else:
            store.release(claimed)
        return _to_response(response)


def _to_response(response: StoredResponse, *, replayed: bool = False) -> JSONResponse:
    headers = dict(response.headers)
    if replayed:
        headers[REPLAYED_HEADER] = "true"
    return JSONResponse(status_code=response.status, content=response.body, headers=headers)


def make_idempotency_dependency(*, required: bool) -> Callable[[Request], Any]:
    """Dependance FastAPI : lit `Idempotency-Key` (obligatoire ou non) et le corps de la requete."""

    async def dependency(request: Request) -> IdempotencyRequest:
        raw = request.headers.get(HEADER)
        if raw is None:
            if required:
                raise ApiError(400, "idempotency_key_required", "L'en-tete Idempotency-Key est obligatoire.")
            key = None
        elif not _KEY.fullmatch(raw):
            raise ApiError(400, "invalid_idempotency_key", "Idempotency-Key invalide (1 a 255 caracteres ASCII).")
        else:
            key = raw
        return IdempotencyRequest(
            key=key,
            method=request.method,
            path=request.url.path,
            query=request.url.query,
            body=await request.body(),
        )

    return dependency
