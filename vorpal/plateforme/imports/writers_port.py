"""Port d'écriture d'un import (H4, ADR-053). Chaque module expose ``module.import_writer``.

``bind(actor)`` rend un ``executor.Writer`` qui écrit par les SERVICES métier, au nom de ``actor``.
"""

from __future__ import annotations

from typing import Protocol

from vorpal.core.security import User
from vorpal.plateforme.imports.executor import Writer


class ImportWriterFactory(Protocol):
    def bind(self, actor: User) -> Writer: ...
