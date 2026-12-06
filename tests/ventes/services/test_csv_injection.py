"""D5 / Ventes : les exports CSV ne peuvent pas executer de formule dans un tableur (OWASP CSV injection)."""

from __future__ import annotations

import pytest

from vorpal.modules.ventes.services.documents import neutralize_cell


@pytest.mark.parametrize(
    "dangerous",
    ["=1+1", "+33", "-2", "@SUM(A1)", "\tx", "\rx", "\nx", "  =cmd|' /C calc'!A0", '=HYPERLINK("http://x","y")'],
)
def test_formula_prefixes_are_neutralised(dangerous: str) -> None:
    result = neutralize_cell(dangerous)
    assert result == "'" + dangerous
    assert not result.lstrip(" ").startswith(("=", "+", "-", "@", "\t", "\r", "\n"))


@pytest.mark.parametrize("safe", ["", "Dupont", "FAC-2026-0001", "A=B", "1+1", "Société « X »", "USD"])
def test_ordinary_text_is_left_unchanged(safe: str) -> None:
    assert neutralize_cell(safe) == safe


def test_neutralisation_is_not_applied_twice_to_already_safe_text() -> None:
    once = neutralize_cell("=SUM(1)")
    assert neutralize_cell(once) == once
