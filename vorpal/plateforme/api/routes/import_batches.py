"""Validation et aperçu d'un import (brique H3, ADR-052). Aucune écriture dans les tables métier.

Droits : ``plateforme.import`` ET ``<module>.view`` (l'aperçu montre des valeurs existantes). Le module doit
tourner pour l'entreprise de la session (R5). Un lot d'une autre entreprise n'existe pas dans la base de
celle-ci : 404. L'envoi est reçu comme dans H1, après les gardes et avec un plafond.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import ConfigDict, TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from vorpal.plateforme.api.deps import Access, ApiServices, get_services
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.routes.import_templates import IMPORT, _active_template, _is_active
from vorpal.plateforme.api.routes.imports import _REQUEST_BODY, _receive
from vorpal.plateforme.api.schemas.declare import contract, file_contract
from vorpal.plateforme.api.schemas.import_batches import (
    ImportActionCode,
    ImportBatchListOut,
    ImportBatchOut,
    ImportContactOut,
    ImportCountsOut,
    ImportDifferenceOut,
    ImportLineOut,
    ImportLinesOut,
    ImportMappedColumnOut,
    ImportModeCode,
    ImportProblemOut,
    ImportUnmatchedOut,
)
from vorpal.plateforme.imports import staging
from vorpal.plateforme.imports.errors import ImportRefused
from vorpal.plateforme.imports.mapping import propose
from vorpal.plateforme.imports.readers import read_file
from vorpal.plateforme.imports.readers_port import ImportReader
from vorpal.plateforme.imports.templates import TEMPLATES, Template
from vorpal.plateforme.imports.upload import single_file
from vorpal.plateforme.imports.validation import MESSAGES, Line, analyze
from vorpal.plateforme.security.rbac import is_allowed

router = APIRouter(prefix="/imports", tags=["Imports"])

_log = logging.getLogger("vorpal.plateforme.imports")
# Un aperçu de 50 000 lignes occupe beaucoup de mémoire : un seul à la fois par processus.
_slots = threading.BoundedSemaphore(1)
_QUEUE_SECONDS = 30.0
_CHOICES: TypeAdapter[dict[str, int | None]] = TypeAdapter(dict[str, int | None], config=ConfigDict(strict=True))

Services = Annotated[ApiServices, Depends(get_services)]
Guarded = Annotated[Access, Depends(IMPORT)]


def _require_view(services: ApiServices, access: Access, template: Template) -> None:
    permission = f"{template.module}.view"
    if not is_allowed(services.authz, access.user, permission):
        raise ApiError(
            403, "permission_denied", "Vous n'avez pas la permission d'effectuer cette action.",
            extra={"permission": permission},
        )  # fmt: skip


def _now(services: ApiServices) -> datetime:
    return services.sessions.clock()


def _batch_out(batch: staging.Batch) -> ImportBatchOut:
    details = batch.details
    return ImportBatchOut(
        id=batch.id,
        template=batch.model,  # type: ignore[arg-type]
        mode=batch.mode,  # type: ignore[arg-type]
        state=batch.state,  # type: ignore[arg-type]
        created_at=batch.created_at.isoformat().replace("+00:00", "Z"),
        expires_at=batch.expires_at.isoformat().replace("+00:00", "Z"),
        format=batch.format,  # type: ignore[arg-type]
        file_fingerprint=batch.file_fingerprint,
        mapping=[ImportMappedColumnOut(**c) for c in details["mapping"]],
        unmatched=[ImportUnmatchedOut(**c) for c in details["unmatched"]],
        counts=ImportCountsOut(**details["counts"]),
        file_warnings=details["file_warnings"],
    )


def _line_out(line: Line) -> ImportLineOut:
    return ImportLineOut(
        line=line.number,
        action=line.action,
        code=line.key,
        name=line.label,
        existing_id=line.existing_id,
        values={k: v for k, v in line.data.items() if k != "contacts"},
        contacts=[ImportContactOut(**c) for c in line.data.get("contacts", [])],
        differences=[ImportDifferenceOut(**d) for d in line.differences],
        problems=[ImportProblemOut(**p, message=MESSAGES[str(p["code"])]) for p in line.problems],  # type: ignore[arg-type]
    )


def _find(services: ApiServices, access: Access, batch_id: str) -> staging.Batch:
    batch = staging.get_batch(access.tenant.engine, batch_id, _now(services))
    if batch is None:
        raise ApiError(404, "batch_not_found", "Lot d'import introuvable.")
    template = _active_template(access, batch.model)
    _require_view(services, access, template)
    return batch


def _with_lines(batch: staging.Batch) -> staging.Batch:
    if batch.state == staging.CANCELLED:
        raise ApiError(409, "batch_cancelled", "Ce lot a été annulé : ses lignes sont effacées.")
    if batch.state == staging.EXPIRED:
        raise ApiError(410, "batch_expired", "Ce lot a expiré : envoyez de nouveau le fichier.")
    return batch


def _choices(raw: str | None) -> dict[str, int | None]:
    if raw is None:
        return {}
    try:
        return _CHOICES.validate_json(raw)
    except ValidationError as exc:
        raise ApiError(422, "invalid_mapping", "La correspondance des colonnes est mal formée.") from exc


@router.post(
    "/batches",
    status_code=201,
    response_model=None,
    summary="Préparer un import (aperçu, sans écriture métier)",
    description=(
        "Lit la PREMIÈRE feuille d'un fichier et met ses lignes en zone d'attente pour 24 heures, avec pour chacune "
        "l'action prévue, les différences et les erreurs. `mode` : add_only (défaut) ou update. `choices` : "
        'objet JSON champ -> position de colonne, par exemple {"name":1}. Aucune donnée métier n\'est écrite.'
    ),
    responses=contract(ImportBatchOut, status=201, errors=(408, 409, 413, 415)),
    openapi_extra=_REQUEST_BODY,
)
def create_batch_route(
    access: Guarded,
    services: Services,
    upload: Annotated[tuple[bytes, bytes], Depends(_receive)],
    template: Annotated[str, Query(max_length=32)],
    mode: Annotated[ImportModeCode, Query()] = "add_only",
    choices: Annotated[str | None, Query(max_length=2000)] = None,
) -> ImportBatchOut:
    model = _active_template(access, template)
    _require_view(services, access, model)
    chosen = _choices(choices)
    engine = access.tenant.engine
    if staging.open_batches(engine, _now(services)) >= staging.MAX_OPEN_BATCHES:
        raise ApiError(409, "too_many_open_batches", "Trop d'imports en attente : annulez-en un d'abord.")
    if not _slots.acquire(timeout=_QUEUE_SECONDS):
        raise ApiError(503, "server_busy", "Trop d'aperçus en cours : réessayez dans un instant.")
    try:
        batch = _prepare(services, access, model, mode, chosen, upload)
    finally:
        _slots.release()
    return _batch_out(batch)


def _prepare(
    services: ApiServices,
    access: Access,
    template: Template,
    mode: str,
    choices: dict[str, int | None],
    upload: tuple[bytes, bytes],
) -> staging.Batch:
    try:
        filename, data = single_file(*upload)
        document = read_file(data, filename)
        sheet = document.sheets[0]
        mapping = propose(template, sheet.headers, choices)
    except ImportRefused as refused:
        raise ApiError(refused.status, refused.code, refused.detail) from refused
    if mapping.missing_required:
        raise ApiError(
            422, "missing_required_columns", "Des colonnes obligatoires ne sont pas associées.",
            extra={"fields": list(mapping.missing_required)},
        )  # fmt: skip
    columns = {key: column for key, (column, _) in mapping.columns.items()}
    reader: ImportReader = getattr(access.tenant.module(template.module), "import_reader")  # noqa: B009
    analysis = analyze(
        template, mode, columns, sheet.rows, reader.records(), reader.defaults(), reader.limits()  # type: ignore[arg-type]
    )
    if not analysis.lines:
        raise ApiError(422, "no_data_rows", "La première feuille ne contient aucune ligne de données.")
    details: dict[str, Any] = {
        "mapping": [
            {"field": k, "column": c, "header": sheet.headers[c]} for k, c in columns.items() if c is not None
        ],
        "unmatched": [{"index": i, "header": sheet.headers[i]} for i in mapping.unmatched],
        "file_warnings": [w.code for w in document.warnings],
    }
    try:
        batch = staging.create_batch(
            access.tenant.engine, model=template.id, mode=mode, user_id=access.principal.utilisateur_id,
            now=_now(services), file_format=document.format, file_fingerprint=hashlib.sha256(data).hexdigest(),
            details=details, analysis=analysis,
        )  # fmt: skip
    except SQLAlchemyError as exc:
        # Jamais la trace : les paramètres de la requête contiennent les données du fichier.
        _log.error("Aperçu d'import non enregistré (%s).", type(exc).__name__)
        raise ApiError(503, "import_storage_failed", "L'aperçu n'a pas pu être enregistré.") from None
    access.tenant.audit.record(
        access.user.username, "IMPORT_PREVIEW", "import_batch", batch.id,
        after={"template": template.id, "mode": mode, **batch.details["counts"]},
    )  # fmt: skip
    return batch


@router.get(
    "/batches",
    response_model=None,
    summary="Lister les imports en attente et récents",
    description="50 lots au plus, les plus récents d'abord, limités aux modèles que l'utilisateur peut voir.",
    responses=contract(ImportBatchListOut),
)
def list_batches_route(access: Guarded, services: Services) -> ImportBatchListOut:
    visible = [
        t.id for t in TEMPLATES.values()
        if _is_active(access, t) and is_allowed(services.authz, access.user, f"{t.module}.view")
    ]  # fmt: skip
    found = staging.list_batches(access.tenant.engine, _now(services), visible)
    return ImportBatchListOut(batches=[_batch_out(b) for b in found])


@router.get(
    "/batches/{batch_id}",
    response_model=None,
    summary="Lire le résumé d'un lot d'import",
    responses=contract(ImportBatchOut),
)
def get_batch_route(batch_id: str, access: Guarded, services: Services) -> ImportBatchOut:
    return _batch_out(_find(services, access, batch_id))


@router.get(
    "/batches/{batch_id}/lines",
    response_model=None,
    summary="Lire les lignes d'un lot, par pages",
    description="`after` : dernier numéro de ligne reçu ; `next_after` vaut null à la dernière page.",
    responses=contract(ImportLinesOut, errors=(409, 410)),
)
def lines_route(
    batch_id: str,
    access: Guarded,
    services: Services,
    after: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    action: Annotated[ImportActionCode | None, Query()] = None,
) -> ImportLinesOut:
    batch = _with_lines(_find(services, access, batch_id))
    found = staging.read_lines(access.tenant.engine, batch.id, after=after, limit=limit + 1, action=action)
    page = found[:limit]
    return ImportLinesOut(
        items=[_line_out(x) for x in page], next_after=page[-1].number if len(found) > limit else None
    )


@router.get(
    "/batches/{batch_id}/report.csv",
    response_class=Response,
    summary="Télécharger le rapport CSV d'un lot",
    responses=file_contract("text/csv", description="Rapport complet, séparateur « ; », UTF-8.", errors=(409, 410)),
)
def report_route(batch_id: str, access: Guarded, services: Services) -> Response:
    batch = _with_lines(_find(services, access, batch_id))
    return Response(
        staging.report_csv(access.tenant.engine, batch),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="rapport_import_{batch.id}.csv"'},
    )


@router.post(
    "/batches/{batch_id}/cancel",
    response_model=None,
    summary="Annuler un lot d'import",
    description="Efface les lignes en attente. Sans effet sur un lot déjà annulé.",
    responses=contract(ImportBatchOut, errors=(409, 410)),
)
def cancel_route(batch_id: str, access: Guarded, services: Services) -> ImportBatchOut:
    before = _find(services, access, batch_id)
    if before.state == staging.EXPIRED:
        raise ApiError(410, "batch_expired", "Ce lot a expiré.")
    if before.state == "running":
        raise ApiError(409, "batch_running", "L'import est en cours : il ne peut plus être annulé.")
    if before.state in ("succeeded", "partial", "failed"):
        raise ApiError(409, "batch_already_executed", "Ce lot a déjà été exécuté.")
    after = staging.cancel_batch(access.tenant.engine, before.id, _now(services))
    assert after is not None
    if after.state not in (staging.CANCELLED, staging.EXPIRED):  # confirmé entre-temps
        raise ApiError(409, "batch_running", "L'import est en cours : il ne peut plus être annulé.")
    if before.state != after.state:
        access.tenant.audit.record(access.user.username, "IMPORT_CANCEL", "import_batch", after.id)
    return _batch_out(after)
