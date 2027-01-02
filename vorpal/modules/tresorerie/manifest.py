"""Manifeste et permissions du module Trésorerie."""

from __future__ import annotations

from vorpal.core.module import ModuleManifest

TREASURY_PERMISSIONS: tuple[str, ...] = (
    "tresorerie.view",  # le module et la clôture, sans aucun solde
    "tresorerie.report",  # soldes, mouvements, export
    "tresorerie.record",
    "tresorerie.count",
    "tresorerie.approve",
    "tresorerie.admin",
)

#: Publié après la validation d'un mouvement saisi en Trésorerie (jamais pour les encaissements
#: de Ventes, déjà annoncés par ``payment.received``).
EVENT_MOVEMENT_VALIDATED = "tresorerie.movement.validated"

TREASURY_MANIFEST = ModuleManifest(
    name="tresorerie",
    version="0.1.0",
    depends=[],
    provides=["treasury"],
    subscribes=[],
    permissions=list(TREASURY_PERMISSIONS),
)
