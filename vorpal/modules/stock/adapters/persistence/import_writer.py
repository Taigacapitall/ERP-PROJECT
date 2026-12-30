"""Écriture des articles importés (H4) : uniquement par ``ItemService``.

Limite : le service n'a pas de version attendue ; seule l'empreinte, relue juste avant, protège la modification.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vorpal.core.import_refusals import business_refusals, record_matches
from vorpal.core.money import Currency
from vorpal.core.security import User
from vorpal.modules.stock.adapters.persistence.import_reader import ItemImportReader
from vorpal.modules.stock.services.items import ItemService


class ItemImportWriter:
    def __init__(self, service: ItemService, reader: ItemImportReader, actor: User) -> None:
        self._service, self._reader, self._actor = service, reader, actor

    def current(self, record_id: str) -> Mapping[str, Any] | None:
        return self._reader.record(record_id)

    def matches(self, record: Mapping[str, Any], data: Mapping[str, Any]) -> bool:
        return record_matches(record, data)

    def create(self, record_id: str, data: Mapping[str, Any]) -> None:
        args = {k: v for k, v in data.items() if k != "code"}
        if "currency" in args:
            args["currency"] = Currency(args["currency"])
        if "quantity_decimals" in args:
            args["quantity_decimals"] = int(args["quantity_decimals"])
        with business_refusals():
            self._service.create_item(self._actor, record_id, **args)

    def update(self, record_id: str, data: Mapping[str, Any], version: int | None) -> None:
        args = {k: v for k, v in data.items() if k != "code"}
        with business_refusals():
            self._service.update_item(self._actor, record_id, **args)


class ItemImportWriterFactory:
    def __init__(self, service: ItemService, reader: ItemImportReader) -> None:
        self._service, self._reader = service, reader

    def bind(self, actor: User) -> ItemImportWriter:
        return ItemImportWriter(self._service, self._reader, actor)
