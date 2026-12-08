"""Profil de l'entreprise et versions d'appartenance (brique D6, additive).

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("entreprises", sa.Column("nif", sa.String(64), nullable=True))
    op.add_column("entreprises", sa.Column("rccm", sa.String(64), nullable=True))
    op.add_column("entreprises", sa.Column("adresse", sa.String(500), nullable=True))
    op.add_column(
        "entreprises", sa.Column("version", sa.Integer, nullable=False, server_default="1")
    )
    op.add_column(
        "appartenances", sa.Column("version", sa.Integer, nullable=False, server_default="1")
    )
    op.add_column(
        "appartenances", sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("appartenances", "modifie_le")
    op.drop_column("appartenances", "version")
    op.drop_column("entreprises", "version")
    op.drop_column("entreprises", "adresse")
    op.drop_column("entreprises", "rccm")
    op.drop_column("entreprises", "nif")
