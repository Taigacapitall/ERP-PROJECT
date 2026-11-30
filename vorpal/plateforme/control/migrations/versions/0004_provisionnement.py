"""Provisionnement d'une entreprise (brique C2, additive).

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "entreprises",
        sa.Column(
            "etat_provisionnement",
            sa.String(20),
            nullable=False,
            server_default="non_provisionnee",
        ),
    )
    op.add_column("entreprises", sa.Column("derniere_erreur", sa.Text, nullable=True))
    op.add_column("entreprises", sa.Column("identifiants_chiffres", sa.Text, nullable=True))
    op.add_column("entreprises", sa.Column("modules_actifs", sa.JSON, nullable=True))
    op.add_column(
        "entreprises",
        sa.Column("provisionnement_verrou_le", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("entreprises", "provisionnement_verrou_le")
    op.drop_column("entreprises", "modules_actifs")
    op.drop_column("entreprises", "identifiants_chiffres")
    op.drop_column("entreprises", "derniere_erreur")
    op.drop_column("entreprises", "etat_provisionnement")
