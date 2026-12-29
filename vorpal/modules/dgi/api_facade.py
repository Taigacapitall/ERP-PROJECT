"""Façade du SIMULATEUR DGI (brique I4, ADR-056) : statut, file d'attente, rejets, relance.

Aucun événement n'est publié : ni Ventes ni la Comptabilité ne sont touchées. Rien n'est envoyé à la DGI.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from vorpal.core.contracts import InvoiceDTO as CoreInvoiceDTO
from vorpal.core.errors import ComplianceError, NotFoundError
from vorpal.modules.dgi.clients.mock import MockMCFClient
from vorpal.modules.dgi.journal import FiscalJournal
from vorpal.modules.dgi.models import CertificationStatus, InvoiceDTO
from vorpal.modules.dgi.outbox import OutboxEntry, OutboxRepository
from vorpal.modules.dgi.retry import RetryPolicy
from vorpal.modules.dgi.service import CertificationService
from vorpal.modules.dgi.tax_groups import TaxGroupTable

Scenario = Literal["accept", "reject", "outage"]

SIMULATOR_DEVICE_ID = "SIMULATEUR-NON-OFFICIEL"
MAX_LISTED = 200


@dataclass(frozen=True)
class SimulatedEntry:
    serial_number: str
    status: str
    attempts: int
    error_code: str | None
    simulation_code: str | None
    updated_at: datetime | None
    next_attempt_at: datetime | None


def _view(entry: OutboxEntry) -> SimulatedEntry:
    cert = entry.invoice.certification if entry.status == CertificationStatus.CERTIFIED else None
    waiting = entry.status == CertificationStatus.RETRY
    return SimulatedEntry(
        serial_number=entry.serial_number,
        status=entry.status.value,
        attempts=entry.attempts,
        error_code=None if entry.status == CertificationStatus.CERTIFIED else entry.last_error_code,
        simulation_code=f"SIMULATION-{cert.authentication_code}" if cert else None,
        updated_at=entry.updated_at,
        next_attempt_at=entry.next_attempt_at if waiting else None,
    )


class DgiSimulatorApi:
    """Soumission et relance idempotentes. Le verrou couvre un seul processus (limite écrite dans l'ADR)."""

    def __init__(
        self,
        *,
        tax_table: TaxGroupTable,
        outbox: OutboxRepository,
        journal: FiscalJournal,
        clock: Callable[[], datetime],
        retry_policy: RetryPolicy | None = None,
    ) -> None:
        self._tax_table = tax_table
        self._outbox = outbox
        self._journal = journal
        self._clock = clock
        self._retry_policy = retry_policy or RetryPolicy()
        self._lock = threading.Lock()

    def entries(self) -> list[SimulatedEntry]:
        rows = sorted(
            self._outbox.list_all(),
            key=lambda e: (e.updated_at.isoformat() if e.updated_at else "", e.serial_number),
            reverse=True,
        )
        return [_view(e) for e in rows[:MAX_LISTED]]

    def submit(self, source: CoreInvoiceDTO, *, cancelled: bool, scenario: Scenario) -> SimulatedEntry:
        """Première soumission. Déjà connue : l'état existant est rendu tel quel (double envoi sans effet).

        Exception : une entrée restée PENDING ou SENT (arrêt en plein traitement) est reprise.
        """
        with self._lock:
            entry = self._outbox.get(source.number)
            if entry is not None and entry.status not in (CertificationStatus.PENDING, CertificationStatus.SENT):
                return _view(entry)
            if cancelled:
                return self._cancel_or_refuse(entry)
            return self._process(source, scenario)

    def retry(self, source: CoreInvoiceDTO, *, cancelled: bool, scenario: Scenario) -> SimulatedEntry:
        with self._lock:
            entry = self._outbox.get(source.number)
            if entry is None:
                raise NotFoundError("Aucune soumission pour cette facture.", code="dgi_entry_not_found")
            if entry.status == CertificationStatus.CERTIFIED:
                return _view(entry)
            if cancelled:
                return self._cancel_or_refuse(entry)
            if entry.status == CertificationStatus.REJECTED:
                after = self._clock()
                if entry.updated_at is not None and after <= entry.updated_at:
                    after = entry.updated_at + timedelta(microseconds=1)
                self._service(source.number, scenario).reopen_rejected(source.number, after)
            return self._process(source, scenario)

    def _cancel_or_refuse(self, entry: OutboxEntry | None) -> SimulatedEntry:
        if entry is None:
            raise ComplianceError("Facture annulée : rien à certifier.", code="dgi_invoice_cancelled")
        entry.status = CertificationStatus.REJECTED
        entry.invoice.status = CertificationStatus.REJECTED
        entry.last_error_code = "INVOICE_CANCELLED"
        entry.last_error_message = "Facture annulée pendant l'attente."
        entry.updated_at = self._clock()
        self._outbox.save(entry)
        self._journal.append(
            invoice_id=entry.invoice.invoice_id,
            serial_number=entry.serial_number,
            status=CertificationStatus.REJECTED,
            request_payload={"serial_number": entry.serial_number},
            response_payload={"error": "INVOICE_CANCELLED"},
            timestamp=entry.updated_at,
        )
        return _view(entry)

    def _service(self, serial: str, scenario: Scenario) -> CertificationService:
        device = MockMCFClient(
            _device_id=SIMULATOR_DEVICE_ID,
            unavailable=scenario == "outage",
            reject_serials={serial} if scenario == "reject" else set(),
            reject_error_code="SIMULATED_REJECTION",
            clock=self._clock,
        )
        return CertificationService(
            device_client=device,
            tax_table=self._tax_table,
            outbox=self._outbox,
            journal=self._journal,
            retry_policy=self._retry_policy,
            clock=self._clock,
        )

    def _process(self, source: CoreInvoiceDTO, scenario: Scenario) -> SimulatedEntry:
        service = self._service(source.number, scenario)
        try:
            invoice: InvoiceDTO = service.convert_core_invoice(source)
        except ComplianceError as exc:
            raise ComplianceError(exc.message, code="dgi_not_transmittable") from exc
        try:
            service.certify_invoice(invoice)
        except ComplianceError:
            # Un rejet de validation est enregistré par le service ; toute autre erreur remonte.
            if service.certification_status(source.number) != CertificationStatus.REJECTED:
                raise
        entry = self._outbox.get(source.number)
        assert entry is not None
        return _view(entry)
