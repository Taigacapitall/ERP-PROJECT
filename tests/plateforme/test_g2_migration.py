"""G2 : migration 0006 (colonnes de `taches`, table `planifications`), additive et réversible (SQLite et PostgreSQL)."""

from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from vorpal.plateforme.control import migrate

NEW_COLUMNS = {"max_tentatives", "verrou_par", "verrou_jusqu_a", "cle_dedoublonnage", "termine_le"}
INDEX = "uq_taches_cle_dedoublonnage_active"


def _columns(engine: Engine, table: str) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns(table)}


def _indexes(engine: Engine, table: str) -> set[str]:
    return {i["name"] for i in inspect(engine).get_indexes(table) if i["name"]}


def test_head_is_0006_with_the_new_columns_table_and_index(engine: Engine) -> None:
    migrate.upgrade(engine)
    assert migrate.current_revision(engine) == "0008"
    assert NEW_COLUMNS <= _columns(engine, "taches")
    assert {"nom", "type_tache", "portee", "prochaine_echeance", "derniere_execution", "actif"} <= _columns(
        engine, "planifications"
    )
    assert INDEX in _indexes(engine, "taches")


def test_upgrade_keeps_existing_tasks_and_downgrade_removes_exactly_what_it_added(engine: Engine) -> None:
    migrate.upgrade(engine, "0005")
    before = _columns(engine, "taches")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO taches (id, type, payload, statut, tentatives, planifiee_le, cree_le, modifie_le) "
                "VALUES ('t1', 'ancien', '{}', 'en_attente', 0, '2026-01-01 00:00:00', "
                "'2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
        )
    migrate.upgrade(engine)
    with engine.connect() as conn:
        row = conn.execute(text("SELECT type, statut, max_tentatives FROM taches WHERE id = 't1'")).one()
    assert tuple(row) == ("ancien", "en_attente", 5)

    migrate.downgrade(engine, "0005")
    assert migrate.current_revision(engine) == "0005"
    assert _columns(engine, "taches") == before
    assert INDEX not in _indexes(engine, "taches")
    assert "planifications" not in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM taches")).scalar_one() == 1

    migrate.upgrade(engine)  # remonte sans erreur
    assert migrate.current_revision(engine) == "0008"


def test_the_status_constraint_is_untouched(migrated: Engine) -> None:
    names = {c["name"] for c in inspect(migrated).get_check_constraints("taches")}
    assert "ck_taches_statut_valide" in names
