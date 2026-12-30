"""Écriture des clients importés (H4) : uniquement par ``CustomerService``."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vorpal.core.import_refusals import business_refusals, record_matches
from vorpal.core.money import Currency
from vorpal.core.security import User
from vorpal.modules.ventes.adapters.persistence.import_reader import CustomerImportReader
from vorpal.modules.ventes.domain.customers import ContactPerson
from vorpal.modules.ventes.services.customers import CustomerService


def _arguments(data: Mapping[str, Any]) -> dict[str, Any]:
    args = {k: v for k, v in data.items() if k != "customer_id"}
    if "payment_terms_days" in args:
        args["payment_terms_days"] = int(args["payment_terms_days"])
    if "preferred_currency" in args:
        args["preferred_currency"] = Currency(args["preferred_currency"])
    if "contacts" in args:
        args["contacts"] = [ContactPerson(**c) for c in args["contacts"]]
    return args


class CustomerImportWriter:
    def __init__(self, service: CustomerService, reader: CustomerImportReader, actor: User) -> None:
        self._service, self._reader, self._actor = service, reader, actor

    def current(self, record_id: str) -> Mapping[str, Any] | None:
        return self._reader.record(record_id)

    def matches(self, record: Mapping[str, Any], data: Mapping[str, Any]) -> bool:
        return record_matches(record, data)

    def create(self, record_id: str, data: Mapping[str, Any]) -> None:
        with business_refusals():
            self._service.create_customer(self._actor, customer_id=record_id, **_arguments(data))

    def update(self, record_id: str, data: Mapping[str, Any], version: int | None) -> None:
        with business_refusals():
            self._service.update_customer(
                self._actor, record_id, expected_version=version, **_arguments(data)
            )


class CustomerImportWriterFactory:
    def __init__(self, service: CustomerService, reader: CustomerImportReader) -> None:
        self._service, self._reader = service, reader

    def bind(self, actor: User) -> CustomerImportWriter:
        return CustomerImportWriter(self._service, self._reader, actor)
