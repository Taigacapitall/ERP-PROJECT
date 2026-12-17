"""File de tâches (brique G2, additive) : colonnes de ``taches`` et table ``planifications``.

Revision ID: 0006
Revises: 0005

``ck_taches_statut_valide`` n'est PAS modifiée : une tâche « morte » est ``echouee`` avec
``tentatives >= max_tentatives``. Réversible sur SQLite (``DROP COLUMN`` natif, comme 0002 à 0005) et
PostgreSQL : l'index partiel est supprimé avant les colonnes qu'il utilise.
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

ACTIVE = "cle_dedoublonnage IS NOT NULL AND statut IN ('en_attente', 'en_cours')"  # = models._TACHE_ACTIVE


def upgrade() -> None:
    op.add_column("taches", sa.Column("max_tentatives", sa.Integer, nullable=False, server_default="5"))
    op.add_column("taches", sa.Column("verrou_par", sa.String(100), nullable=True))
    op.add_column("taches", sa.Column("verrou_jusqu_a", sa.DateTime(timezone=True), nullable=True))
    op.add_column("taches", sa.Column("cle_dedoublonnage", sa.String(200), nullable=True))
    op.add_column("taches", sa.Column("termine_le", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "uq_taches_cle_dedoublonnage_active",
        "taches",
        ["cle_dedoublonnage"],
        unique=True,
        postgresql_where=sa.text(ACTIVE),
        sqlite_where=sa.text(ACTIVE),
    )
    op.create_table(
        "planifications",
        sa.Column("nom", sa.String(100), primary_key=True),
        sa.Column("type_tache", sa.String(100), nullable=False),
        sa.Column("portee", sa.String(20), nullable=False),
        sa.Column("intervalle_secondes", sa.Integer, nullable=True),
        sa.Column("heure_utc", sa.String(5), nullable=True),
        sa.Column("prochaine_echeance", sa.DateTime(timezone=True), nullable=False),
        sa.Column("derniere_execution", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actif", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.CheckConstraint(
            "portee IN ('plateforme', 'par_entreprise')", name="ck_planifications_portee_valide"
        ),
        sa.CheckConstraint(
            "(intervalle_secondes IS NULL) <> (heure_utc IS NULL)",
            name="ck_planifications_recurrence_valide",
        ),
    )
    op.create_index(
        "ix_planifications_actif_prochaine_echeance", "planifications", ["actif", "prochaine_echeance"]
    )


def downgrade() -> None:
    op.drop_index("ix_planifications_actif_prochaine_echeance", table_name="planifications")
    op.drop_table("planifications")
    op.drop_index("uq_taches_cle_dedoublonnage_active", table_name="taches")
    op.drop_column("taches", "termine_le")
    op.drop_column("taches", "cle_dedoublonnage")
    op.drop_column("taches", "verrou_jusqu_a")
    op.drop_column("taches", "verrou_par")
    op.drop_column("taches", "max_tentatives")
