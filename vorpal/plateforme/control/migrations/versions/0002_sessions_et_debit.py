"""Sessions, appareils de confiance et limitation de débit (brique B4, additive).

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "entreprises",
        sa.Column("appareils_confiance_autorises", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "seaux_debit",
        sa.Column("cle", sa.String(200), primary_key=True),
        sa.Column("jetons", sa.Float, nullable=False),
        sa.Column("maj_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer, nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("seaux_debit")
    op.drop_column("entreprises", "appareils_confiance_autorises")
