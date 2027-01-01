"""Façade d'API du Stock (brique I2) : types simples en entrée, dictionnaires en sortie.

La Plateforme l'atteint par typage structurel (``module.api``) sans rien importer d'ici (R1). Aucune règle
de stock ici : écritures et contrôles restent dans le domaine et les services.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from vorpal.core.money import Currency, Money
from vorpal.core.security import User
from vorpal.modules.stock.adapters.persistence.listing import (
    Converter,
    DuplicateKeyError,
    SessionFactory,
    SqlList,
    sql_list,
)
from vorpal.modules.stock.adapters.persistence.mappers import (
    inventory_from_models,
    item_from_model,
    level_from_model,
    movement_from_model,
)
from vorpal.modules.stock.domain.errors import (
    StockConflictError,
    StockNotFoundError,
    StockValidationError,
)
from vorpal.modules.stock.domain.inventory import InventoryCount
from vorpal.modules.stock.domain.items import StockItem
from vorpal.modules.stock.domain.levels import StockLevel
from vorpal.modules.stock.domain.movements import StockMovement
from vorpal.modules.stock.domain.values import ZERO, normalize_code
from vorpal.modules.stock.domain.warehouses import DEFAULT_WAREHOUSE, Warehouse
from vorpal.modules.stock.ports.unit_of_work import StockUnitOfWork
from vorpal.modules.stock.services.inventory import InventoryService
from vorpal.modules.stock.services.items import ItemService
from vorpal.modules.stock.services.movements import MovementService, QuantityLine, ReceiptLine
from vorpal.modules.stock.services.queries import StockQueryService
from vorpal.modules.stock.services.warehouses import WarehouseService


def item_dict(item: StockItem, levels: Sequence[StockLevel]) -> dict[str, Any]:
    on_hand = sum((level.quantity for level in levels), ZERO)
    threshold = item.reorder_threshold
    return {
        "code": item.code,
        "name": item.name,
        "unit": item.unit,
        "currency": item.currency,
        "quantity_decimals": item.quantity_decimals,
        "category": item.category,
        "reorder_threshold": threshold,
        "is_active": item.is_active,
        "on_hand": on_hand,
        "levels": [
            {"warehouse_code": lv.warehouse_code, "quantity": lv.quantity, "value": lv.value}
            for lv in levels
        ],
    }


def warehouse_dict(warehouse: Warehouse) -> dict[str, Any]:
    return {"code": warehouse.code, "name": warehouse.name, "is_active": warehouse.is_active}


def movement_dict(movement: StockMovement) -> dict[str, Any]:
    return {
        "id": movement.id,
        "number": movement.number,
        "movement_type": movement.movement_type,
        "item_code": movement.item_code,
        "warehouse_code": movement.warehouse_code,
        "movement_date": movement.movement_date,
        "quantity_delta": movement.quantity_delta,
        "quantity_after": movement.quantity_after,
        "value_delta": movement.value_delta,
        "currency": movement.currency,
        "source_type": movement.source_type,
        "reason": movement.reason,
        "actor": movement.actor,
    }


def count_summary(count: InventoryCount) -> dict[str, Any]:
    return {
        "id": count.id,
        "number": count.number,
        "warehouse_code": count.warehouse_code,
        "count_date": count.count_date,
        "status": count.status,
        "notes": count.notes,
    }


class StockApi:
    def __init__(
        self,
        uow_factory: Callable[[], StockUnitOfWork],
        sessions: SessionFactory,
        items: ItemService,
        warehouses: WarehouseService,
        movements: MovementService,
        inventory: InventoryService,
        queries: StockQueryService,
    ) -> None:
        self._uow = uow_factory
        self._sessions = sessions
        self._items = items
        self._warehouses = warehouses
        self._movements = movements
        self._inventory = inventory
        self._queries = queries

    # -- listes ---------------------------------------------------------------------------------
    def list_port(self, resource: str) -> SqlList:
        converters: dict[str, Converter] = {
            "items": lambda row, levels: item_dict(
                item_from_model(row), [level_from_model(lv) for lv in levels]
            ),
            "movements": lambda row, _: movement_dict(movement_from_model(row)),
            "counts": lambda row, _: count_summary(inventory_from_models(row, [])),
        }
        if resource not in converters:
            raise StockNotFoundError(f"Liste inconnue : {resource}.")
        return sql_list(self._sessions, resource, converters[resource])

    # -- réceptions d'achat -----------------------------------------------------------------------
    def receipt_problem(
        self, *, warehouse_code: str, currency: str, lines: Sequence[tuple[str, Decimal]]
    ) -> tuple[str, str] | None:
        """(code, message) si la réception ne pourrait pas entrer en stock ; sinon ``None``."""
        if not lines:
            return None
        with self._uow() as uow:
            warehouse = uow.warehouses.get(normalize_code(warehouse_code, "Le code entrepot"))
            if warehouse is None or not warehouse.is_active:
                return (
                    "stock_warehouse_missing",
                    f"Entrepot '{warehouse_code}' absent ou desactive dans le Stock.",
                )
            for code, quantity in lines:
                item = uow.items.get(normalize_code(code, "Le code article"))
                if item is None:
                    return ("stock_item_missing", f"Article '{code}' absent du catalogue Stock.")
                if not item.is_active:
                    return ("stock_item_inactive", f"Article '{item.code}' desactive dans le Stock.")
                if item.currency.value != currency:
                    detail = f"Article '{item.code}' valorise en {item.currency.value}"
                    return ("stock_currency_mismatch", f"{detail}, reception en {currency}.")
                try:
                    item.quantity(quantity, "La quantite recue")
                except StockValidationError:
                    return (
                        "stock_quantity_precision",
                        f"Article '{item.code}' : {item.quantity_decimals} decimale(s) au plus.",
                    )
        return None

    def purchase_catalog(self) -> dict[str, Any]:
        """Articles et état de l'entrepôt de réception, pour les formulaires d'achat."""
        with self._uow() as uow:
            main = uow.warehouses.get(DEFAULT_WAREHOUSE)
            items = sorted(uow.items.list_all(), key=lambda item: item.code)
        state = "missing" if main is None else "ok" if main.is_active else "inactive"
        return {
            "warehouse": state,
            "warehouse_code": DEFAULT_WAREHOUSE,
            "items": [
                {
                    "code": item.code,
                    "name": item.name,
                    "unit": item.unit,
                    "currency": item.currency,
                    "is_active": item.is_active,
                }
                for item in items
            ],
        }

    # -- articles et entrepôts ------------------------------------------------------------------
    def _item(self, code: str) -> dict[str, Any]:
        with self._uow() as uow:
            item = uow.items.get(code)
            if item is None:
                raise StockNotFoundError(f"Article '{code}' introuvable.")
            return item_dict(item, uow.levels.list_by_item(item.code))

    def create_item(self, actor: User, **values: Any) -> dict[str, Any]:
        if values.get("currency") is not None:
            values["currency"] = Currency(values["currency"])
        try:
            item = self._items.create_item(actor, **values)
        except DuplicateKeyError as exc:  # deux créations simultanées du même code
            raise StockConflictError("Un article avec ce code existe deja.") from exc
        return self._item(item.code)

    def update_item(self, actor: User, code: str, changes: dict[str, Any]) -> dict[str, Any]:
        """``changes`` ne porte que les champs envoyés ; un seuil ``None`` efface le seuil."""
        clear = "reorder_threshold" in changes and changes["reorder_threshold"] is None
        self._items.update_item(
            actor,
            code,
            name=changes.get("name"),
            category=changes.get("category"),
            reorder_threshold=changes.get("reorder_threshold"),
            clear_reorder_threshold=clear,
        )
        return self._item(code)

    def set_item_active(self, actor: User, code: str, active: bool) -> dict[str, Any]:
        change = self._items.reactivate_item if active else self._items.deactivate_item
        return self._item(change(actor, code).code)

    def warehouses(self, actor: User) -> dict[str, Any]:
        rows = self._queries.list_warehouses(actor, include_inactive=True)
        return {"items": [warehouse_dict(w) for w in rows]}

    def create_warehouse(self, actor: User, code: str, name: str) -> dict[str, Any]:
        try:
            return warehouse_dict(self._warehouses.create_warehouse(actor, code, name))
        except DuplicateKeyError as exc:
            raise StockConflictError("Un entrepot avec ce code existe deja.") from exc

    def set_warehouse_active(self, actor: User, code: str, active: bool) -> dict[str, Any]:
        change = (
            self._warehouses.reactivate_warehouse
            if active
            else self._warehouses.deactivate_warehouse
        )
        return warehouse_dict(change(actor, code))

    def alerts(self, actor: User) -> dict[str, Any]:
        return {
            "items": [
                {
                    "code": row.item.code,
                    "name": row.item.name,
                    "unit": row.item.unit,
                    "quantity": row.quantity,
                    "threshold": row.threshold,
                }
                for row in self._queries.low_stock_items(actor)
            ]
        }

    # -- mouvements -----------------------------------------------------------------------------
    def move(
        self,
        actor: User,
        *,
        reference: str,
        kind: str,
        item_code: str,
        warehouse_code: str,
        movement_date: date,
        quantity: str,
        to_warehouse_code: str | None,
        unit_cost: str | None,
        reason: str,
    ) -> dict[str, Any]:
        """Un article par opération : l'identifiant client devient la référence (unicité en base)."""
        if kind == "transfer" and not to_warehouse_code:
            raise StockValidationError("L'entrepot de destination est obligatoire.")
        if kind != "transfer" and to_warehouse_code:
            raise StockValidationError("Destination reservee aux transferts.")
        if kind != "receipt" and unit_cost is not None:
            raise StockValidationError("Le cout unitaire est reserve aux entrees.")
        common: dict[str, Any] = {"reference": reference, "reason": reason}
        if kind == "receipt":
            if unit_cost is None:
                raise StockValidationError("Le cout unitaire est obligatoire pour une entree.")
            money = Money(unit_cost, self._item(item_code)["currency"])  # type: ignore[arg-type]
            done = self._movements.receive_stock(
                actor, warehouse_code, movement_date,
                [ReceiptLine(item_code, quantity, money)], **common,
            )
        elif kind == "issue":
            done = self._movements.issue_stock(
                actor, warehouse_code, movement_date, [QuantityLine(item_code, quantity)], **common
            )
        else:
            done = self._movements.transfer_stock(
                actor, warehouse_code, str(to_warehouse_code), movement_date,
                [QuantityLine(item_code, quantity)], **common,
            )
        return {"items": [movement_dict(movement) for movement in done]}

    # -- inventaire -----------------------------------------------------------------------------
    def get_count(self, actor: User, count_id: str) -> dict[str, Any]:
        count = self._queries.get_count(actor, count_id)
        lines = []
        with self._uow() as uow:
            for line in sorted(count.lines, key=lambda ln: ln.item_code):
                level = uow.levels.get(line.item_code, count.warehouse_code)
                current = level.quantity if level is not None else ZERO
                lines.append(
                    {
                        "item_code": line.item_code,
                        "theoretical_quantity": line.theoretical_quantity,
                        "current_quantity": current,
                        "counted_quantity": line.counted_quantity,
                        "unit_cost": line.unit_cost,
                        "moved": current != line.theoretical_quantity,
                    }
                )
        return {**count_summary(count), "lines": lines}

    def open_count(
        self, actor: User, count_id: str, warehouse_code: str, count_date: date, notes: str
    ) -> dict[str, Any]:
        try:
            self._inventory.open_count(actor, count_id, warehouse_code, count_date, notes=notes)
        except DuplicateKeyError as exc:
            raise StockConflictError("Cette fiche d'inventaire existe deja.") from exc
        return self.get_count(actor, count_id)

    def record_count(
        self, actor: User, count_id: str, item_code: str, quantity: str, unit_cost: str | None
    ) -> dict[str, Any]:
        money = None
        if unit_cost is not None:
            money = Money(unit_cost, self._item(item_code)["currency"])  # type: ignore[arg-type]
        self._inventory.record_count(actor, count_id, item_code, quantity, money)
        return self.get_count(actor, count_id)

    def validate_count(self, actor: User, count_id: str) -> dict[str, Any]:
        self._inventory.validate_count(actor, count_id)
        return self.get_count(actor, count_id)

    def cancel_count(self, actor: User, count_id: str) -> dict[str, Any]:
        self._inventory.cancel_count(actor, count_id)
        return self.get_count(actor, count_id)
