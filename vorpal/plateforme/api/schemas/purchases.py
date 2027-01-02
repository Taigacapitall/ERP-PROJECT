"""Contrats de réponse des Achats (I1, stricts : D8)."""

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


class SupplierOut(ResponseModel):
    id: str
    name: str
    nif: str | None
    rccm: str | None
    address: str | None
    payment_terms_days: int
    preferred_currency: CurrencyCode
    is_active: bool


class SupplierItem(SupplierOut, VersionStamp):
    pass


class SupplierPage(Page[SupplierItem]):
    pass


class PurchaseOrderLineOut(ResponseModel):
    line_id: str
    item_code: str
    designation: str
    quantity_ordered: DecimalStr
    quantity_received: DecimalStr
    unit_price_ht: DecimalStr
    vat_rate: DecimalStr
    discount_rate: DecimalStr
    stocked: bool
    vat_code: str | None


class PurchaseOrderOut(ResponseModel):
    id: str
    number: str | None
    supplier_id: str
    order_date: IsoDate
    currency: CurrencyCode
    status: Literal["DRAFT", "CONFIRMED", "PARTIALLY_RECEIVED", "RECEIVED", "CANCELLED"]
    notes: str
    total_ht: DecimalStr
    total_vat: DecimalStr
    total_ttc: DecimalStr
    lines: list[PurchaseOrderLineOut]


class PurchaseOrderItem(PurchaseOrderOut, VersionStamp):
    pass


class PurchaseOrderPage(Page[PurchaseOrderItem]):
    pass


class QuantityLineOut(ResponseModel):
    order_line_id: str
    quantity: DecimalStr


class ReceiptOut(ResponseModel):
    id: str
    number: str | None
    purchase_order_id: str
    supplier_id: str
    receipt_date: IsoDate
    currency: CurrencyCode
    status: Literal["DRAFT", "VALIDATED", "CANCELLED"]
    lines: list[QuantityLineOut]


class SupplierInvoiceOut(ResponseModel):
    id: str
    supplier_id: str
    purchase_order_id: str
    reference: str
    invoice_date: IsoDate
    due_date: IsoDate
    currency: CurrencyCode
    status: Literal["RECORDED", "CANCELLED"]
    total_ht: DecimalStr
    total_vat: DecimalStr
    total_ttc: DecimalStr
    lines: list[QuantityLineOut]


class SupplierInvoiceItem(SupplierInvoiceOut, VersionStamp):
    pass


class SupplierInvoicePage(Page[SupplierInvoiceItem]):
    pass


class DebtOut(ResponseModel):
    supplier_id: str
    supplier_name: str
    currency: CurrencyCode
    total_ttc: DecimalStr
    paid: DecimalStr | None = None  # présents si la Trésorerie est active
    remaining: DecimalStr | None = None


class DebtList(ResponseModel):
    items: list[DebtOut]


class CatalogItemOut(ResponseModel):
    code: str
    name: str
    unit: str
    currency: CurrencyCode
    is_active: bool


class VatChoiceOut(ResponseModel):
    code: str
    rate: DecimalStr
    label_fr: str
    label_en: str


class PurchaseCatalog(ResponseModel):
    stock_enabled: bool
    warehouse: Literal["ok", "missing", "inactive"]
    warehouse_code: str
    items: list[CatalogItemOut]
    vat_status: Literal["A_VALIDER"]
    vat_choices: list[VatChoiceOut]
    item_vat: dict[str, str]
    supplier_vat: dict[str, str]
