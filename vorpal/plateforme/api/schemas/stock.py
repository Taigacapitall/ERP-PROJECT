"""Contrats de réponse du Stock (brique I2, stricts : D8)."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import (
    CurrencyCode,
    DecimalStr,
    IsoDate,
    Page,
    ResponseModel,
    VersionStamp,
)


class LevelOut(ResponseModel):
    warehouse_code: str
    quantity: DecimalStr
    value: DecimalStr


class ItemOut(ResponseModel):
    code: str
    name: str
    unit: str
    currency: CurrencyCode
    quantity_decimals: int
    category: str
    reorder_threshold: DecimalStr | None
    is_active: bool
    on_hand: DecimalStr
    levels: list[LevelOut]


class ItemRow(ItemOut, VersionStamp):
    pass


class ItemPage(Page[ItemRow]):
    pass


class WarehouseOut(ResponseModel):
    code: str
    name: str
    is_active: bool


class WarehouseList(ResponseModel):
    items: list[WarehouseOut]


class MovementOut(ResponseModel):
    id: str
    number: str
    movement_type: Literal[
        "RECEIPT", "ISSUE", "TRANSFER_IN", "TRANSFER_OUT", "ADJUSTMENT", "REVALUATION"
    ]
    item_code: str
    warehouse_code: str
    movement_date: IsoDate
    quantity_delta: DecimalStr
    quantity_after: DecimalStr
    value_delta: DecimalStr
    currency: CurrencyCode
    source_type: str
    reason: str
    actor: str


class MovementRow(MovementOut, VersionStamp):
    pass


class MovementPage(Page[MovementRow]):
    pass


class MovementList(ResponseModel):
    items: list[MovementOut]


class AlertOut(ResponseModel):
    code: str
    name: str
    unit: str
    quantity: DecimalStr
    threshold: DecimalStr


class AlertList(ResponseModel):
    items: list[AlertOut]


CountStatus = Literal["DRAFT", "VALIDATED", "CANCELLED"]


class CountSummary(ResponseModel):
    id: str
    number: str | None
    warehouse_code: str
    count_date: IsoDate
    status: CountStatus
    notes: str


class CountRow(CountSummary, VersionStamp):
    pass


class CountPage(Page[CountRow]):
    pass


class CountLineOut(ResponseModel):
    item_code: str
    theoretical_quantity: DecimalStr
    current_quantity: DecimalStr
    counted_quantity: DecimalStr | None
    unit_cost: DecimalStr | None
    moved: bool


class CountOut(CountSummary):
    lines: list[CountLineOut]
