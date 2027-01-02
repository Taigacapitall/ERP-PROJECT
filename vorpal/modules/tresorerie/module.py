"""Point d'assemblage du module Trésorerie. Il n'importe aucun autre module métier."""

from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from vorpal.core.context import AppContext
from vorpal.core.module import BaseModule, ModuleManifest
from vorpal.modules.tresorerie.manifest import TREASURY_MANIFEST
from vorpal.modules.tresorerie.models import apply_treasury_migrations
from vorpal.modules.tresorerie.service import TreasuryService


class TresorerieModule(BaseModule):
    manifest: ModuleManifest = TREASURY_MANIFEST

    def __init__(self) -> None:
        self.api: TreasuryService | None = None

    def install(self, ctx: AppContext) -> None:
        apply_treasury_migrations(ctx.db)

    def start(self, ctx: AppContext) -> None:
        apply_treasury_migrations(ctx.db)
        self.api = TreasuryService(
            sessionmaker(bind=ctx.db, expire_on_commit=False),
            ctx.authz, ctx.audit, ctx.event_bus, ctx.clock,
        )

    def stop(self) -> None:
        self.api = None

    def healthcheck(self) -> bool:
        return self.api is not None
