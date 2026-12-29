"""Contrats de réponse du simulateur DGI (brique I4, stricts : D8)."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import ResponseModel


class DgiEntryOut(ResponseModel):
    serial_number: str
    status: Literal["PENDING", "SENT", "CERTIFIED", "REJECTED", "RETRY"]
    attempts: int
    error_code: str | None
    simulation_code: str | None
    updated_at: str | None
    next_attempt_at: str | None
    simulator: Literal[True]


class DgiEntryList(ResponseModel):
    simulator: Literal[True]
    items: list[DgiEntryOut]
