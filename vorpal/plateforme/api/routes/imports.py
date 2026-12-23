"""Analyse d'un fichier à importer (brique H1) : ``POST /api/v1/imports/inspect``.

Rien n'est écrit ni conservé. Le corps n'est PAS déclaré à FastAPI (``UploadFile`` le lirait en entier avant
les gardes) : il est reçu après la session, le CSRF, l'abonnement et la permission, avec un plafond appliqué
pendant la réception, sans se fier à ``Content-Length``. La route est synchrone : l'analyse tourne dans un fil,
et au plus ``_PARALLEL`` analyses à la fois par processus.
"""

from __future__ import annotations

import threading
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, Request

from vorpal.plateforme.api.deps import Access, require_permission
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.schemas.declare import contract
from vorpal.plateforme.api.schemas.imports import (
    ImportInspectionOut,
    ImportSheetOut,
    ImportWarningOut,
)
from vorpal.plateforme.imports.errors import ImportRefused
from vorpal.plateforme.imports.limits import DEFAULT_LIMITS
from vorpal.plateforme.imports.readers import read_file
from vorpal.plateforme.imports.upload import boundary_of, single_file

router = APIRouter(prefix="/imports", tags=["Imports"])

IMPORT = require_permission("plateforme.import")
PREVIEW_ROWS = 20
_ENVELOPE_BYTES = 16 * 1024  # frontières et en-têtes multipart, en plus du fichier
_RECEIVE_SECONDS = 60.0
_PARALLEL = 2
_QUEUE_SECONDS = 15.0
_slots = threading.BoundedSemaphore(_PARALLEL)


def _problem(refused: ImportRefused) -> ApiError:
    return ApiError(refused.status, refused.code, refused.detail)


async def _receive(
    request: Request, access: Annotated[Access, Depends(IMPORT)]
) -> tuple[bytes, bytes]:
    """Corps borné et frontière multipart. Dépend de la garde : rien n'est lu avant elle."""
    try:
        boundary = boundary_of(request.headers.get("content-type", ""))
    except ImportRefused as refused:
        raise _problem(refused) from refused
    body = bytearray()
    try:
        with anyio.fail_after(_RECEIVE_SECONDS):
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > DEFAULT_LIMITS.max_file_bytes + _ENVELOPE_BYTES:
                    raise ApiError(413, "file_too_large", "Le fichier dépasse 10 Mo.")
    except TimeoutError as exc:
        raise ApiError(408, "upload_timeout", "L'envoi du fichier est trop lent.") from exc
    return bytes(body), boundary


_REQUEST_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}


@router.post(
    "/inspect",
    response_model=None,
    summary="Analyser un fichier à importer",
    description=(
        "Lit un fichier .xlsx, .xlsm ou .csv (10 Mo et 50 000 lignes au plus) et rend ses feuilles, "
        "en-têtes, 20 premières lignes, nombres de lignes et avertissements. Rien n'est écrit ni conservé."
    ),
    responses=contract(ImportInspectionOut, errors=(408, 413, 415)),
    openapi_extra=_REQUEST_BODY,
)
def inspect_route(upload: Annotated[tuple[bytes, bytes], Depends(_receive)]) -> ImportInspectionOut:
    if not _slots.acquire(timeout=_QUEUE_SECONDS):
        raise ApiError(503, "server_busy", "Trop d'analyses en cours : réessayez dans un instant.")
    try:
        filename, data = single_file(*upload)
        document = read_file(data, filename, keep_rows=PREVIEW_ROWS)
    except ImportRefused as refused:
        raise _problem(refused) from refused
    finally:
        _slots.release()
    return ImportInspectionOut(
        format=document.format,
        sheets=[
            ImportSheetOut(
                name=sheet.name,
                headers=list(sheet.headers),
                preview_rows=[list(row) for row in sheet.rows],
                row_count=sheet.row_count,
            )
            for sheet in document.sheets
        ],
        warnings=[ImportWarningOut(code=w.code, message=w.message) for w in document.warnings],
    )
