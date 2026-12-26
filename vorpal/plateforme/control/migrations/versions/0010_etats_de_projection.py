"""Retard de projection par entreprise, pour les métriques (brique F1, additive).

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "projections_etat",
        sa.Column("entreprise_id", sa.String(36), nullable=False),
        sa.Column("projecteur", sa.String(64), nullable=False),
        sa.Column("retard", sa.Integer, nullable=False),
        sa.Column("rejets", sa.Integer, nullable=False),
        sa.Column("en_erreur", sa.Boolean, nullable=False),
        sa.Column("mesure_le", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("entreprise_id", "projecteur", name="pk_projections_etat"),
        sa.ForeignKeyConstraint(
            ["entreprise_id"], ["entreprises.id"], name="fk_projections_etat_entreprise_id", ondelete="CASCADE"
        ),
    )


def downgrade() -> None:
    op.drop_table("projections_etat")
