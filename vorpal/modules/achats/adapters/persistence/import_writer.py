"""Écriture des fournisseurs importés (H4) : uniquement par ``SupplierService``.

Limite : le service n'a pas de version attendue ; seule l'empreinte, relue juste avant, protège la modification.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vorpal.core.import_refusals import business_refusals, record_matches
from vorpal.core.money import Currency
from vorpal.core.security import User
from vorpal.modules.achats.adapters.persistence.import_reader import SupplierImportReader
from vorpal.modules.achats.domain.suppliers import SupplierContact
from vorpal.modules.achats.services.suppliers import SupplierService


def _arguments(data: Mapping[str, Any]) -> dict[str, Any]:
    args = {k: v for k, v in data.items() if k != "supplier_id"}
    if "payment_terms_days" in args:
        args["payment_terms_days"] = int(args["payment_terms_days"])
    if "preferred_currency" in args:
        args["preferred_currency"] = Currency(args["preferred_currency"])
    if "contacts" in args:
        args["contacts"] = [SupplierContact(**{k: v or "" for k, v in c.items()}) for c in args["contacts"]]
    return args


class SupplierImportWriter:
    def __init__(self, service: SupplierService, reader: SupplierImportReader, actor: User) -> None:
        self._service, self._reader, self._actor = service, reader, actor

    def current(self, record_id: str) -> Mapping[str, Any] | None:
        return self._reader.record(record_id)

    def matches(self, record: Mapping[str, Any], data: Mapping[str, Any]) -> bool:
        return record_matches(record, data)

    def create(self, record_id: str, data: Mapping[str, Any]) -> None:
        with business_refusals():
            self._service.create_supplier(self._actor, record_id, **_arguments(data))

    def update(self, record_id: str, data: Mapping[str, Any], version: int | None) -> None:
        with business_refusals():
            self._service.update_supplier(self._actor, record_id, **_arguments(data))


class SupplierImportWriterFactory:
    def __init__(self, service: SupplierService, reader: SupplierImportReader) -> None:
        self._service, self._reader = service, reader

    def bind(self, actor: User) -> SupplierImportWriter:
        return SupplierImportWriter(self._service, self._reader, actor)
