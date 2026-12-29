"""Module DGI en mode SIMULATEUR (brique I4, ADR-056) : constructible sans argument par la Plateforme.

``DgiModule`` (client injecté, abonné au bus) reste inchangé pour le futur raccordement réel (I5).
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session, sessionmaker

from vorpal.core.context import AppContext
from vorpal.modules.dgi.api_facade import SIMULATOR_DEVICE_ID, DgiSimulatorApi
from vorpal.modules.dgi.clients.mock import MockMCFClient
from vorpal.modules.dgi.module import DgiModule
from vorpal.modules.dgi.persistence import SqlFiscalJournal, SqlOutboxRepository
from vorpal.modules.dgi.tax_groups import TaxGroupTable

# A_VALIDER : correspondance des codes Ventes provisoires, valable pour le SIMULATEUR seulement.
SIMULATOR_TAX_MAPPINGS = {"A": "TG-01", "E": "TG-HC"}


def _simulator_tax_table() -> TaxGroupTable:
    base = TaxGroupTable.from_json_file()
    today = datetime.now(UTC).date()
    return TaxGroupTable(base.list_active_on(today), SIMULATOR_TAX_MAPPINGS)


class DgiSimulatorModule(DgiModule):
    def __init__(self) -> None:
        super().__init__(MockMCFClient(_device_id=SIMULATOR_DEVICE_ID), _simulator_tax_table())
        self.api: DgiSimulatorApi | None = None

    def start(self, ctx: AppContext) -> None:
        if self._session_factory is None:
            self.install(ctx)
        assert self._session_factory is not None
        factory: sessionmaker[Session] = self._session_factory
        self.api = DgiSimulatorApi(
            tax_table=self._tax_table,
            outbox=SqlOutboxRepository(factory),
            journal=SqlFiscalJournal(factory),
            clock=ctx.clock,
        )

    def stop(self) -> None:
        self.api = None

    def healthcheck(self) -> bool:
        return self.api is not None
