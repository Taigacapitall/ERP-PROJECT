"""Routes HTTP de la Comptabilité native (brique I3).

Aucun module métier importé (R1) : la façade ``module.api`` est appelée par typage structurel. Permission
ET module actif sont vérifiés sur chaque route. L'entreprise vient de la session. Écritures immuables :
ni PATCH ni DELETE ; aucune ressource modifiable n'ayant de version, ``If-Match`` est refusé.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from vorpal.plateforme.api.deps import Access, ApiServices, get_services, require_permission
from vorpal.plateforme.api.encoding import jsonable, parse_client_uuid
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.filters import parse_list_query
from vorpal.plateforme.api.idempotency import (
    IdempotencyRequest,
    IdempotencyStore,
    StoredResponse,
    make_idempotency_dependency,
)
from vorpal.plateforme.api.pagination import CursorCodec, paginate
from vorpal.plateforme.api.schemas import accounting as out
from vorpal.plateforme.api.schemas.declare import CONFLICT, LISTING, contract, file_contract
from vorpal.plateforme.exports import accounting as books
from vorpal.plateforme.exports import xlsx

BASE = "/accounting"
MAX_JOURNAL_ENTRIES = 5000

_VIEW_GUARD = require_permission("compta.view")
_POST_GUARD = require_permission("compta.post")
_ADMIN_GUARD = require_permission("compta.admin")


def _api(access: Access) -> Any:
    api = getattr(access.tenant.module("comptabilite"), "api", None)
    if api is None:
        raise ApiError(503, "module_unavailable", "La Comptabilité n'est pas prête pour cette entreprise.")
    return api


def _view(access: Annotated[Access, Depends(_VIEW_GUARD)]) -> Access:
    _api(access)
    return access


def _post(access: Annotated[Access, Depends(_POST_GUARD)]) -> Access:
    _api(access)
    return access


def _admin(access: Annotated[Access, Depends(_ADMIN_GUARD)]) -> Access:
    _api(access)
    return access


View = Annotated[Access, Depends(_view)]
Post = Annotated[Access, Depends(_post)]
Admin = Annotated[Access, Depends(_admin)]
ServicesDep = Annotated[ApiServices, Depends(get_services)]
Key = Annotated[IdempotencyRequest, Depends(make_idempotency_dependency(required=True))]
EntryId = Annotated[str, Path(min_length=1, max_length=64)]
YearCode = Annotated[str, Path(min_length=4, max_length=16, pattern=r"^[0-9A-Za-z-]+$")]
Prefix = Annotated[str | None, Query(pattern=r"^[0-9]{1,10}$")]

Amount = Annotated[str, Field(pattern=r"^\d{1,13}(\.\d{1,2})?$")]
Currency3 = Annotated[str, Field(pattern=r"^(USD|CDF)$")]
AccountCode = Annotated[str, Field(pattern=r"^[1-9]\d{0,9}$")]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EntryLineIn(_Body):
    account_code: AccountCode
    debit: Amount | None = None
    credit: Amount | None = None
    label: str = Field("", max_length=255)
    partner_ref: str | None = Field(None, max_length=128)


class EntryIn(_Body):
    id: str
    journal_code: str = Field(min_length=1, max_length=16)
    entry_date: date
    currency: Currency3
    exchange_rate: str | None = Field(None, pattern=r"^\d{1,9}(\.\d{1,12})?$")
    label: str = Field("", max_length=500)
    reference: str = Field("", max_length=255)
    lines: list[EntryLineIn] = Field(min_length=2, max_length=200)


class ReverseIn(_Body):
    reason: str = Field(min_length=1, max_length=500)
    on_date: date | None = None


class AccountIn(_Body):
    code: AccountCode
    name: str = Field(min_length=1, max_length=255)
    reconcilable: bool = False


class JournalIn(_Body):
    code: str = Field(pattern=r"^[A-Z0-9_-]{1,16}$")
    name: str = Field(min_length=1, max_length=255)
    kind: str = Field(max_length=32)
    currency: Currency3 | None = None
    default_account: AccountCode | None = None


class YearIn(_Body):
    year: int = Field(ge=2000, le=2100)


class LockIn(_Body):
    until: date
    confirm: date


class CloseIn(_Body):
    confirm: str = Field(max_length=16)


def _audit(access: Access, action: str, entity: str, entity_id: str, after: dict[str, object]) -> None:
    """Audit signé de l'acteur. N'avale PAS les erreurs : sans trace, pas d'opération sensible."""
    who = access.user.username if access.principal.operateur_vorpal else access.principal.utilisateur_id
    access.tenant.audit.record(who, action, entity, entity_id, before={}, after=after)


def _idempotent(
    access: Access, services: ApiServices, idem: IdempotencyRequest, run: Callable[[], StoredResponse]
) -> Response:
    return idem.execute(
        IdempotencyStore(services.control_engine),
        entreprise_id=access.tenant.entreprise_id,
        user_id=access.principal.utilisateur_id,
        operation=run,
    )


def _listing(request: Request, access: Access, services: ApiServices, resource: str) -> dict[str, Any]:
    port = _api(access).list_port(resource)
    query = parse_list_query(request.query_params.multi_items(), port.fields())
    return paginate(
        port,
        query,
        codec=CursorCodec(services.cursor_key),
        entreprise_id=access.tenant.entreprise_id,
        serialize=jsonable,
    )


def _no_if_match(request: Request) -> None:
    if request.headers.get("If-Match") is not None:
        raise ApiError(400, "if_match_unsupported", "If-Match n'est pas pris en charge ici.")


def _data(value: Any) -> dict[str, Any]:
    return cast("dict[str, Any]", jsonable(value))


router = APIRouter(tags=["Comptabilité"])


# ------------------------------------------------------------------ plan, journaux, périodes
@router.get(f"{BASE}/accounts", response_model=None, responses=contract(out.AccountPage, errors=LISTING))
def list_accounts(request: Request, access: View, services: ServicesDep) -> dict[str, Any]:
    return _listing(request, access, services, "accounts")


@router.post(
    f"{BASE}/accounts",
    status_code=201,
    response_model=None,
    responses=contract(out.AccountOut, status=201, errors=CONFLICT),
)
def add_account(body: AccountIn, access: Admin) -> dict[str, Any]:
    result = _data(_api(access).add_account(access.user, **body.model_dump()))
    _audit(access, "accounting.account.create", "compta_account", body.code, {"name": body.name})
    return result


@router.get(f"{BASE}/journals", response_model=None, responses=contract(out.JournalList))
def list_journals(access: View) -> dict[str, Any]:
    return _data(_api(access).journals())


@router.post(
    f"{BASE}/journals",
    status_code=201,
    response_model=None,
    responses=contract(out.JournalOut, status=201, errors=CONFLICT),
)
def add_journal(body: JournalIn, access: Admin) -> dict[str, Any]:
    result = _data(_api(access).add_journal(access.user, **body.model_dump()))
    _audit(access, "accounting.journal.create", "compta_journal", body.code, {"kind": body.kind})
    return result


@router.get(f"{BASE}/periods", response_model=None, responses=contract(out.PeriodsOut))
def get_periods(access: View) -> dict[str, Any]:
    return _data(_api(access).periods())


@router.post(
    f"{BASE}/fiscal-years",
    status_code=201,
    response_model=None,
    responses=contract(out.PeriodsOut, status=201, errors=CONFLICT),
)
def add_fiscal_year(body: YearIn, access: Admin) -> dict[str, Any]:
    result = _data(_api(access).create_fiscal_year(access.user, body.year))
    _audit(access, "accounting.year.create", "compta_fiscal_year", str(body.year), {})
    return result


@router.post(f"{BASE}/lock", response_model=None, responses=contract(out.PeriodsOut, errors=CONFLICT))
def lock_period(body: LockIn, access: Admin) -> dict[str, Any]:
    if body.confirm != body.until:
        raise ApiError(422, "confirmation_mismatch", "La confirmation ne correspond pas à la date.")
    day = body.until.isoformat()
    _audit(access, "accounting.lock.requested", "compta_period", day, {"until": day})
    return _data(_api(access).lock_until(access.user, body.until))


@router.post(
    f"{BASE}/fiscal-years/{{code}}/close",
    response_model=None,
    responses=contract(out.CloseOut, errors=CONFLICT),
)
def close_fiscal_year(
    code: YearCode, body: CloseIn, request: Request, access: Admin, services: ServicesDep, idem: Key
) -> Response:
    _no_if_match(request)
    if body.confirm != code:
        raise ApiError(422, "confirmation_mismatch", "La confirmation ne correspond pas à l'exercice.")

    def run() -> StoredResponse:
        _audit(access, "accounting.year.close.requested", "compta_fiscal_year", code, {})
        result = _data(_api(access).close_fiscal_year(access.user, code))
        _audit(access, "accounting.year.closed", "compta_fiscal_year", code, result)
        return StoredResponse(200, result, {})

    return _idempotent(access, services, idem, run)


# ------------------------------------------------------------------ écritures
@router.get(f"{BASE}/entries", response_model=None, responses=contract(out.EntryPage, errors=LISTING))
def list_entries(request: Request, access: View, services: ServicesDep) -> dict[str, Any]:
    return _listing(request, access, services, "entries")


@router.get(f"{BASE}/entries/{{entry_id}}", response_model=None, responses=contract(out.EntryOut))
def get_entry(entry_id: EntryId, access: View) -> dict[str, Any]:
    return _data(_api(access).entry(entry_id))


@router.post(
    f"{BASE}/entries",
    status_code=201,
    response_model=None,
    responses=contract(out.EntryOut, status=201, location=True, errors=CONFLICT),
)
def post_entry(
    body: EntryIn, request: Request, access: Post, services: ServicesDep, idem: Key
) -> Response:
    _no_if_match(request)
    entry_id = parse_client_uuid(body.id, field_name="id")

    def run() -> StoredResponse:
        entry = _data(
            _api(access).post_entry(
                access.user,
                entry_id=entry_id,
                journal_code=body.journal_code,
                entry_date=body.entry_date,
                currency=body.currency,
                exchange_rate=body.exchange_rate,
                label=body.label,
                reference=body.reference,
                lines=[line.model_dump() for line in body.lines],
            )
        )
        _audit(access, "accounting.entry.post", "compta_entry", entry["id"], {"number": entry["number"]})
        return StoredResponse(201, entry, {"Location": f"/api/v1{BASE}/entries/{entry['id']}"})

    return _idempotent(access, services, idem, run)


@router.post(
    f"{BASE}/entries/{{entry_id}}/reverse",
    status_code=201,
    response_model=None,
    responses=contract(out.EntryOut, status=201, errors=CONFLICT),
)
def reverse_entry(
    entry_id: EntryId,
    body: ReverseIn,
    request: Request,
    access: Post,
    services: ServicesDep,
    idem: Key,
) -> Response:
    _no_if_match(request)

    def run() -> StoredResponse:
        entry = _data(
            _api(access).reverse_entry(access.user, entry_id, on_date=body.on_date, reason=body.reason)
        )
        _audit(access, "accounting.entry.reverse", "compta_entry", entry_id, {"reversal": entry["id"]})
        return StoredResponse(201, entry, {})

    return _idempotent(access, services, idem, run)


# ------------------------------------------------------------------ états
def _trial(access: Access, date_from: date, date_to: date) -> dict[str, Any]:
    return cast("dict[str, Any]", _api(access).trial_balance(access.user, date_from, date_to))


def _ledger(access: Access, date_from: date, date_to: date, prefix: str | None) -> dict[str, Any]:
    return cast("dict[str, Any]", _api(access).general_ledger(access.user, date_from, date_to, prefix))


def _sheet(access: Access, as_of: date) -> dict[str, Any]:
    return cast("dict[str, Any]", _api(access).balance_sheet(access.user, as_of))


def _income(access: Access, date_from: date, date_to: date) -> dict[str, Any]:
    return cast("dict[str, Any]", _api(access).income_statement(access.user, date_from, date_to))


@router.get(f"{BASE}/reports/trial-balance", response_model=None, responses=contract(out.TrialBalanceOut))
def trial_balance(date_from: date, date_to: date, access: View) -> dict[str, Any]:
    return _data(_trial(access, date_from, date_to))


@router.get(f"{BASE}/reports/general-ledger", response_model=None, responses=contract(out.GeneralLedgerOut))
def general_ledger(date_from: date, date_to: date, access: View, account_prefix: Prefix = None) -> dict[str, Any]:
    return _data(_ledger(access, date_from, date_to, account_prefix))


@router.get(f"{BASE}/reports/balance-sheet", response_model=None, responses=contract(out.StatementOut))
def balance_sheet(as_of: date, access: View) -> dict[str, Any]:
    return _data(_sheet(access, as_of))


@router.get(f"{BASE}/reports/income-statement", response_model=None, responses=contract(out.StatementOut))
def income_statement(date_from: date, date_to: date, access: View) -> dict[str, Any]:
    return _data(_income(access, date_from, date_to))


def _xlsx(filename: str, build: Callable[[], bytes]) -> Response:
    try:
        content = build()
    except xlsx.XlsxUnavailableError as exc:
        raise ApiError(503, "xlsx_unavailable", "L'export .xlsx n'est pas disponible.") from exc
    except xlsx.XlsxTooLargeError as exc:
        raise ApiError(422, "export_too_large", str(exc)) from exc
    return Response(
        content=content,
        media_type=xlsx.XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}.xlsx"'},
    )


_FILE = file_contract(xlsx.XLSX_MEDIA_TYPE, description="Classeur .xlsx")


@router.get(f"{BASE}/exports/trial-balance.xlsx", response_class=Response, responses=_FILE)
def export_trial_balance(date_from: date, date_to: date, access: View) -> Response:
    return _xlsx("balance", lambda: books.trial_balance(_trial(access, date_from, date_to)))


@router.get(f"{BASE}/exports/general-ledger.xlsx", response_class=Response, responses=_FILE)
def export_ledger(date_from: date, date_to: date, access: View, account_prefix: Prefix = None) -> Response:
    return _xlsx("grand-livre", lambda: books.general_ledger(_ledger(access, date_from, date_to, account_prefix)))


@router.get(f"{BASE}/exports/balance-sheet.xlsx", response_class=Response, responses=_FILE)
def export_balance_sheet(as_of: date, access: View) -> Response:
    return _xlsx("bilan", lambda: books.statement(_sheet(access, as_of)))


@router.get(f"{BASE}/exports/income-statement.xlsx", response_class=Response, responses=_FILE)
def export_income(date_from: date, date_to: date, access: View) -> Response:
    return _xlsx("compte-de-resultat", lambda: books.statement(_income(access, date_from, date_to)))


@router.get(f"{BASE}/exports/journal.xlsx", response_class=Response, responses=_FILE)
def export_journal(date_from: date, date_to: date, access: View) -> Response:
    port = _api(access).list_port("entries")
    result = port.list(
        limit=MAX_JOURNAL_ENTRIES,
        sort=[("entry_date", False), ("number", False)],
        filters=[("entry_date", "gte", date_from), ("entry_date", "lte", date_to)],
    )
    if result.has_more:
        raise ApiError(422, "export_too_large", "Trop d'écritures : réduisez la période.")
    return _xlsx("journal", lambda: books.journal([i.versioned.entity for i in result.items]))
