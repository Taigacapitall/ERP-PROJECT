"""Modèles d'import et correspondance des colonnes (brique H2, ADR-045). Aucune écriture.

Un modèle n'existe pour une entreprise que si son module TOURNE pour elle (entreprise lue dans la session, R5).
Modèle inconnu ou module inactif : même réponse 404.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from vorpal.plateforme.api.deps import Access, require_permission
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.schemas.declare import contract, file_contract
from vorpal.plateforme.api.schemas.import_templates import (
    ImportAmbiguityOut,
    ImportColumnOut,
    ImportFieldOut,
    ImportLabelsOut,
    ImportMappedFieldOut,
    ImportMappingIn,
    ImportMappingOut,
    ImportTemplateOut,
    ImportTemplatesOut,
)
from vorpal.plateforme.exports.xlsx import XLSX_MEDIA_TYPE
from vorpal.plateforme.imports.errors import ImportRefused
from vorpal.plateforme.imports.mapping import propose
from vorpal.plateforme.imports.templates import (
    TEMPLATES,
    Language,
    Template,
    build_template,
    filename,
)

router = APIRouter(prefix="/imports", tags=["Imports"])

IMPORT = require_permission("plateforme.import")
_RUNNING = "RUNNING"


def _is_active(access: Access, template: Template) -> bool:
    return bool(access.tenant.module_states.get(template.module) == _RUNNING)


def _active_template(access: Access, template_id: str) -> Template:
    template = TEMPLATES.get(template_id)
    if template is None or not _is_active(access, template):
        raise ApiError(404, "template_not_found", "Modèle d'import indisponible.")
    return template


@router.get(
    "/templates",
    response_model=None,
    summary="Lister les modèles d'import disponibles",
    description="Modèles des modules actifs de l'entreprise de la session, avec leurs champs.",
    responses=contract(ImportTemplatesOut),
)
def list_templates_route(access: Annotated[Access, Depends(IMPORT)]) -> ImportTemplatesOut:
    return ImportTemplatesOut(
        templates=[
            ImportTemplateOut(
                id=t.id,
                label=ImportLabelsOut(fr=t.fr, en=t.en),
                fields=[
                    ImportFieldOut(key=f.key, label=ImportLabelsOut(fr=f.fr, en=f.en), required=f.required)
                    for f in t.fields
                ],
            )
            for t in TEMPLATES.values()
            if _is_active(access, t)
        ]
    )


@router.get(
    "/templates/{template_id}",
    response_class=Response,
    summary="Télécharger un modèle d'import (.xlsx)",
    description="Classeur vide à remplir (première feuille) et feuille d'aide. `lang` : fr ou en.",
    responses=file_contract(XLSX_MEDIA_TYPE, description="Classeur modèle."),
)
def download_template_route(
    template_id: str,
    access: Annotated[Access, Depends(IMPORT)],
    lang: Annotated[Language, Query()] = "fr",
) -> Response:
    template = _active_template(access, template_id)
    try:
        content = build_template(template, lang)
    except ImportRefused as refused:
        raise ApiError(refused.status, refused.code, refused.detail) from refused
    return Response(
        content,
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename(template, lang)}"'},
    )


@router.post(
    "/mapping",
    response_model=None,
    summary="Proposer ou vérifier la correspondance des colonnes",
    description=(
        "Associe les en-têtes d'un fichier aux champs d'un modèle. `choices` impose les choix de l'utilisateur. "
        "Rien n'est écrit ni conservé."
    ),
    responses=contract(ImportMappingOut),
)
def mapping_route(body: ImportMappingIn, access: Annotated[Access, Depends(IMPORT)]) -> ImportMappingOut:
    template = _active_template(access, body.template)
    try:
        result = propose(template, body.headers, body.choices)
    except ImportRefused as refused:
        raise ApiError(refused.status, refused.code, refused.detail) from refused
    required = {f.key: f.required for f in template.fields}
    return ImportMappingOut(
        template=template.id,
        fields=[
            ImportMappedFieldOut(
                field=key,
                required=required[key],
                column=column,
                header=None if column is None else body.headers[column],
                source=source,
            )
            for key, (column, source) in result.columns.items()
        ],
        unmatched=[ImportColumnOut(index=i, header=body.headers[i]) for i in result.unmatched],
        ambiguous=[ImportAmbiguityOut(field=k, columns=list(v)) for k, v in result.ambiguous.items()],
        missing_required=list(result.missing_required),
        complete=not result.missing_required,
    )
