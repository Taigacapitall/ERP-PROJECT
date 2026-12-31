"""Implementations SQLAlchemy des repositories du module Achats."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from vorpal.core.money import Currency
from vorpal.modules.achats.adapters.persistence.mappers import (
    landed_cost_from_model,
    landed_cost_to_model,
    order_from_model,
    order_to_model,
    receipt_from_model,
    receipt_to_model,
    supplier_from_model,
    supplier_to_model,
)
from vorpal.modules.achats.adapters.persistence.models import (
    GoodsReceiptLineModel,
    GoodsReceiptModel,
    LandedCostModel,
    PurchaseOrderLineModel,
    PurchaseOrderModel,
    SupplierInvoiceModel,
    SupplierModel,
)
from vorpal.modules.achats.domain.landed_costs import LandedCostDocument
from vorpal.modules.achats.domain.purchase_orders import PurchaseOrder
from vorpal.modules.achats.domain.receipts import GoodsReceipt
from vorpal.modules.achats.domain.supplier_invoices import (
    SupplierInvoice,
    SupplierInvoiceLine,
    SupplierInvoiceStatus,
)
from vorpal.modules.achats.domain.suppliers import Supplier
from vorpal.modules.achats.ports.repositories import (
    GoodsReceiptRepository,
    LandedCostRepository,
    PurchaseOrderRepository,
    SupplierInvoiceRepository,
    SupplierRepository,
)


class SqlSupplierRepository(SupplierRepository):
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, supplier_id: str) -> Supplier | None:
        model = self._session.get(SupplierModel, supplier_id)
        return supplier_from_model(model) if model is not None else None

    def add(self, supplier: Supplier) -> None:
        self._session.merge(supplier_to_model(supplier))

    def list_all(self) -> list[Supplier]:
        rows = self._session.scalars(select(SupplierModel)).all()
        return [supplier_from_model(row) for row in rows]


class SqlPurchaseOrderRepository(PurchaseOrderRepository):
    def lock(self, order_id: str) -> None:
        # PostgreSQL : verrou de ligne. SQLite sérialise déjà les écritures.
        self._session.execute(
            select(PurchaseOrderModel.id).where(PurchaseOrderModel.id == order_id).with_for_update()
        )

    def __init__(self, session: Session) -> None:
        self._session = session

    def _load_order(self, header: PurchaseOrderModel) -> PurchaseOrder:
        lines = list(
            self._session.scalars(
                select(PurchaseOrderLineModel).where(
                    PurchaseOrderLineModel.purchase_order_id == header.id
                )
            ).all()
        )
        return order_from_model(header, lines)

    def get(self, order_id: str) -> PurchaseOrder | None:
        header = self._session.get(PurchaseOrderModel, order_id)
        return self._load_order(header) if header is not None else None

    def get_by_number(self, number: str) -> PurchaseOrder | None:
        header = self._session.scalar(
            select(PurchaseOrderModel).where(PurchaseOrderModel.number == number)
        )
        return self._load_order(header) if header is not None else None

    def add(self, order: PurchaseOrder) -> None:
        header, lines = order_to_model(order)
        self._session.merge(header)
        existing_lines = self._session.scalars(
            select(PurchaseOrderLineModel).where(
                PurchaseOrderLineModel.purchase_order_id == order.id
            )
        ).all()
        for existing in existing_lines:
            self._session.delete(existing)
        self._session.flush()
        for line in lines:
            self._session.merge(line)

    def list_all(self) -> list[PurchaseOrder]:
        headers = self._session.scalars(select(PurchaseOrderModel)).all()
        return [self._load_order(h) for h in headers]


class SqlGoodsReceiptRepository(GoodsReceiptRepository):
    def __init__(self, session: Session) -> None:
        self._session = session

    def _load_receipt(self, header: GoodsReceiptModel) -> GoodsReceipt:
        lines = list(
            self._session.scalars(
                select(GoodsReceiptLineModel).where(
                    GoodsReceiptLineModel.goods_receipt_id == header.id
                )
            ).all()
        )
        return receipt_from_model(header, lines)

    def get(self, receipt_id: str) -> GoodsReceipt | None:
        header = self._session.get(GoodsReceiptModel, receipt_id)
        return self._load_receipt(header) if header is not None else None

    def get_by_number(self, number: str) -> GoodsReceipt | None:
        header = self._session.scalar(
            select(GoodsReceiptModel).where(GoodsReceiptModel.number == number)
        )
        return self._load_receipt(header) if header is not None else None

    def add(self, receipt: GoodsReceipt) -> None:
        header, lines = receipt_to_model(receipt)
        self._session.merge(header)
        existing_lines = self._session.scalars(
            select(GoodsReceiptLineModel).where(
                GoodsReceiptLineModel.goods_receipt_id == receipt.id
            )
        ).all()
        for existing in existing_lines:
            self._session.delete(existing)
        self._session.flush()
        for line in lines:
            self._session.merge(line)

    def list_by_order(self, purchase_order_id: str) -> list[GoodsReceipt]:
        headers = self._session.scalars(
            select(GoodsReceiptModel).where(
                GoodsReceiptModel.purchase_order_id == purchase_order_id
            )
        ).all()
        return [self._load_receipt(h) for h in headers]

    def list_all(self) -> list[GoodsReceipt]:
        headers = self._session.scalars(select(GoodsReceiptModel)).all()
        return [self._load_receipt(h) for h in headers]


class SqlLandedCostRepository(LandedCostRepository):
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, landed_cost_id: str) -> LandedCostDocument | None:
        model = self._session.get(LandedCostModel, landed_cost_id)
        return landed_cost_from_model(model) if model is not None else None

    def add(self, document: LandedCostDocument) -> None:
        self._session.merge(landed_cost_to_model(document))

    def list_by_receipt(self, goods_receipt_id: str) -> list[LandedCostDocument]:
        rows = self._session.scalars(
            select(LandedCostModel).where(LandedCostModel.goods_receipt_id == goods_receipt_id)
        ).all()
        return [landed_cost_from_model(row) for row in rows]

    def list_all(self) -> list[LandedCostDocument]:
        rows = self._session.scalars(select(LandedCostModel)).all()
        return [landed_cost_from_model(row) for row in rows]


class SqlSupplierInvoiceRepository(SupplierInvoiceRepository):
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, invoice_id: str) -> SupplierInvoice | None:
        row = self._session.get(SupplierInvoiceModel, invoice_id)
        return None if row is None else invoice_from_row(row)

    def add(self, invoice: SupplierInvoice) -> None:
        current = self._session.get(SupplierInvoiceModel, invoice.id)
        self._session.merge(
            SupplierInvoiceModel(
                version=1 if current is None else current.version + 1,
                updated_at=datetime.now(UTC),
                id=invoice.id, supplier_id=invoice.supplier_id, purchase_order_id=invoice.purchase_order_id,
                reference=invoice.reference, invoice_date=invoice.invoice_date, due_date=invoice.due_date,
                currency=invoice.currency.value, status=invoice.status.value, total_ht=invoice.total_ht,
                total_vat=invoice.total_vat, total_ttc=invoice.total_ttc,
                lines_json=json.dumps(
                    [[x.order_line_id, str(x.quantity), str(x.unit_price_ht), str(x.vat_rate), str(x.discount_rate)]
                     for x in invoice.lines]
                ),
            )
        )
        self._session.flush()

    def list_by_order(self, purchase_order_id: str) -> list[SupplierInvoice]:
        stmt = select(SupplierInvoiceModel).where(SupplierInvoiceModel.purchase_order_id == purchase_order_id)
        return [invoice_from_row(row) for row in self._session.scalars(stmt)]

    def reference_used(self, supplier_id: str, reference: str) -> bool:
        stmt = select(SupplierInvoiceModel.id).where(
            SupplierInvoiceModel.supplier_id == supplier_id, SupplierInvoiceModel.reference == reference
        )
        return self._session.scalar(stmt.limit(1)) is not None


def invoice_from_row(row: SupplierInvoiceModel) -> SupplierInvoice:
    return SupplierInvoice(
        row.id, row.supplier_id, row.purchase_order_id, row.reference, row.invoice_date, row.due_date,
        Currency(row.currency),
        tuple(
            SupplierInvoiceLine(i, Decimal(q), Decimal(p), Decimal(v), Decimal(d))
            for i, q, p, v, d in json.loads(row.lines_json)
        ),
        row.total_ht, row.total_vat, row.total_ttc, SupplierInvoiceStatus(row.status),
    )
