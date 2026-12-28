"""État de la réconciliation des agrégats par entreprise (brique F4, additive).

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reconciliations_etat",
        sa.Column("entreprise_id", sa.String(36), nullable=False),
        sa.Column("projecteur", sa.String(64), nullable=False),
        sa.Column("statut", sa.String(16), nullable=False),
        sa.Column("ecarts", sa.Integer, nullable=False),
        sa.Column("empreinte", sa.String(64), nullable=True),
        sa.Column("tente_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verifie_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dernier_ecart_le", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("entreprise_id", "projecteur", name="pk_reconciliations_etat"),
        sa.ForeignKeyConstraint(
            ["entreprise_id"], ["entreprises.id"],
            name="fk_reconciliations_etat_entreprise_id", ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("reconciliations_etat")
