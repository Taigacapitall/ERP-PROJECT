"""Séparation des tâches (brique B7, additive) : politiques et demandes d'approbation.

Revision ID: 0008
Revises: 0007

La descente supprime les deux tables (réglages et demandes perdus), rien d'autre.
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def _company(table: str) -> sa.Column[str]:
    return sa.Column(
        "entreprise_id",
        sa.String(36),
        sa.ForeignKey("entreprises.id", name=f"fk_{table}_entreprise_id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "politiques_approbation",
        _company("politiques_approbation"),
        sa.Column("operation", sa.String(40), nullable=False),
        sa.Column("createur_distinct", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("seuil_montant", sa.String(40), nullable=True),
        sa.Column("seuil_devise", sa.String(3), nullable=True),
        sa.Column("modifie_le", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("entreprise_id", "operation"),
        sa.CheckConstraint(
            "(seuil_montant IS NULL) = (seuil_devise IS NULL)",
            name="ck_politiques_approbation_seuil_complet",
        ),
    )
    op.create_table(
        "demandes_approbation",
        sa.Column("id", sa.String(36), primary_key=True),
        _company("demandes_approbation"),
        sa.Column("operation", sa.String(40), nullable=False),
        sa.Column("cible_id", sa.String(64), nullable=False),
        sa.Column("cible_version", sa.Integer, nullable=False),
        sa.Column("empreinte", sa.String(64), nullable=False),
        sa.Column(
            "demandeur_id",
            sa.String(36),
            sa.ForeignKey(
                "utilisateurs.id", name="fk_demandes_approbation_demandeur_id", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("createur", sa.String(254), nullable=True),
        sa.Column("montant", sa.String(40), nullable=True),
        sa.Column("devise", sa.String(3), nullable=True),
        sa.Column("statut", sa.String(20), nullable=False),
        sa.Column(
            "valideur_id",
            sa.String(36),
            sa.ForeignKey(
                "utilisateurs.id", name="fk_demandes_approbation_valideur_id", ondelete="SET NULL"
            ),
            nullable=True,
        ),
        sa.Column("cree_le", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expire_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decide_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consommee_le", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "statut IN ('en_attente', 'approuvee', 'rejetee', 'annulee', 'consommee')",
            name="ck_demandes_approbation_statut_valide",
        ),
    )
    op.create_index(
        "ix_demandes_approbation_entreprise_id_cree_le",
        "demandes_approbation",
        ["entreprise_id", "cree_le"],
    )


def downgrade() -> None:
    op.drop_index("ix_demandes_approbation_entreprise_id_cree_le", table_name="demandes_approbation")
    op.drop_table("demandes_approbation")
    op.drop_table("politiques_approbation")
