"""Confirmation, avancement et résultats d'un import (brique H4, ADR-053).

Confirmer exige ``plateforme.import``, ``<module>.view`` et ``<module>.create`` ; la tâche les revérifie.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import Response

from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.routes.import_batches import (
    Guarded,
    Services,
    _find,
    _now,
    _with_lines,
)
from vorpal.plateforme.api.schemas.declare import contract, file_contract
from vorpal.plateforme.api.schemas.import_execution import (
    ImportLineResultOut,
    ImportProgressOut,
    ImportResultsOut,
)
from vorpal.plateforme.imports import execution, staging
from vorpal.plateforme.imports.job import IMPORTS_EXECUTE, dedup_key
from vorpal.plateforme.imports.templates import TEMPLATES
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.security.rbac import is_allowed

router = APIRouter(prefix="/imports", tags=["Imports"])


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat().replace("+00:00", "Z")


def _progress(engine_access: Guarded, batch: staging.Batch) -> ImportProgressOut:
    engine = engine_access.tenant.engine
    counts = execution.journal_counts(engine, batch.id)
    run = execution.get_execution(engine, batch.id)
    planned = batch.details["counts"]
    return ImportProgressOut(
        id=batch.id,
        state=batch.state,  # type: ignore[arg-type]
        total=planned["create"] + planned["update"],
        processed=counts["done"] + counts["conflict"] + counts["failed"],
        done=counts["done"],
        conflict=counts["conflict"],
        failed=counts["failed"],
        requested_at=_iso(run.requested_at) if run else None,
        started_at=_iso(run.started_at) if run else None,
        finished_at=_iso(run.finished_at) if run else None,
        stop_code=run.stop_code if run else None,
        stop_message=execution.CODE_MESSAGES.get(run.stop_code or "") if run else None,
    )


@router.post(
    "/batches/{batch_id}/confirm",
    status_code=202,
    response_model=None,
    summary="Confirmer un import : l'exécuter en tâche de fond",
    description=(
        "Lot prêt : exécution. Lot partiel ou échoué : reprise des lignes non importées. Répéter l'appel est "
        "sans effet sur les lignes déjà importées."
    ),
    responses=contract(ImportProgressOut, status=202, errors=(409, 410)),
)
def confirm_route(batch_id: str, access: Guarded, services: Services) -> ImportProgressOut:
    batch = _with_lines(_find(services, access, batch_id))
    permission = f"{TEMPLATES[batch.model].module}.create"
    if not is_allowed(services.authz, access.user, permission):
        raise ApiError(
            403, "permission_denied", "Vous n'avez pas la permission d'effectuer cette action.",
            extra={"permission": permission},
        )  # fmt: skip
    if access.principal.operateur_vorpal:
        raise ApiError(403, "support_import_forbidden", "Le support ne peut pas lancer un import.")
    if batch.state == execution.SUCCEEDED:
        return _progress(access, batch)
    if batch.details["counts"]["create"] + batch.details["counts"]["update"] == 0:
        raise ApiError(409, "nothing_to_import", "Aucune ligne de ce lot n'est à importer.")
    engine = access.tenant.engine
    if batch.state != execution.RUNNING:
        if execution.confirm(engine, batch.id, access.principal.utilisateur_id, _now(services)):
            access.tenant.audit.record(
                access.user.username, "IMPORT_CONFIRM", "import_batch", batch.id,
                after={"template": batch.model, **{k: str(v) for k, v in batch.details["counts"].items()}},
            )  # fmt: skip
    batch = _find(services, access, batch.id)
    if batch.state == execution.RUNNING:
        # Dépôt dédoublonné : répare aussi un lot « en cours » dont la tâche a disparu.
        TaskQueue(services.control_engine, clock=services.sessions.clock).enqueue(
            IMPORTS_EXECUTE,
            entreprise_id=access.tenant.entreprise_id,
            payload={"batch_id": batch.id},
            dedup_key=dedup_key(access.tenant.entreprise_id, batch.id),
        )
    elif batch.state not in execution.FINAL:
        raise ApiError(409, "batch_not_ready", "Ce lot n'est pas prêt à être importé.")
    return _progress(access, batch)


@router.get(
    "/batches/{batch_id}/progress",
    response_model=None,
    summary="Suivre l'avancement d'un import",
    responses=contract(ImportProgressOut),
)
def progress_route(batch_id: str, access: Guarded, services: Services) -> ImportProgressOut:
    return _progress(access, _find(services, access, batch_id))


@router.get(
    "/batches/{batch_id}/results",
    response_model=None,
    summary="Lire les résultats d'un import, par ligne",
    description="`after` : dernier numéro de ligne reçu ; `next_after` vaut null à la dernière page.",
    responses=contract(ImportResultsOut, errors=(409, 410)),
)
def results_route(
    batch_id: str,
    access: Guarded,
    services: Services,
    after: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ImportResultsOut:
    batch = _with_lines(_find(services, access, batch_id))
    found = staging.read_lines(access.tenant.engine, batch.id, after=after, limit=limit + 1)
    page = found[:limit]
    return ImportResultsOut(
        items=[
            ImportLineResultOut(
                line=r.line, action=r.action, code=r.code, result=r.result,  # type: ignore[arg-type]
                reason=r.reason, message=r.message,
            )
            for r in execution.results(access.tenant.engine, batch, page)
        ],
        next_after=page[-1].number if len(found) > limit else None,
    )  # fmt: skip


@router.get(
    "/batches/{batch_id}/results.csv",
    response_class=Response,
    summary="Télécharger le rapport d'exécution (CSV)",
    responses=file_contract("text/csv", description="Séparateur « ; », UTF-8.", errors=(409, 410)),
)
def results_csv_route(batch_id: str, access: Guarded, services: Services) -> Response:
    batch = _with_lines(_find(services, access, batch_id))
    return Response(
        execution.results_csv(access.tenant.engine, batch),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="resultats_import_{batch.id}.csv"'},
    )
