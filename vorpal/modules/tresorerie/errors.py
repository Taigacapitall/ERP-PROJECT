"""Erreurs du module : le code stable est traduit par la Plateforme (422, 409, 404)."""

from __future__ import annotations

from vorpal.core.errors import ConflictError, NotFoundError, ValidationError


class TreasuryValidationError(ValidationError):
    def __init__(self, message: str, code: str = "validation_error") -> None:
        super().__init__(message, code)


class TreasuryConflictError(ConflictError):
    def __init__(self, message: str, code: str = "conflict") -> None:
        super().__init__(message, code)


class TreasuryNotFoundError(NotFoundError):
    def __init__(self, message: str, code: str = "not_found") -> None:
        super().__init__(message, code)
