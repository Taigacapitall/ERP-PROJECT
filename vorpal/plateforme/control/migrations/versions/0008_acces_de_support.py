"""Accès de support de Vorpal (brique C5, additive).

Revision ID: 0008
Revises: 0007

Trois colonnes : ``utilisateurs.operateur_vorpal`` (faux), ``entreprises.support_autorise`` (vrai) et
``octrois_support.ecriture`` (faux). Réversible sur SQLite (``DROP COLUMN`` natif) et PostgreSQL.
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "utilisateurs",
        sa.Column("operateur_vorpal", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "entreprises",
        sa.Column("support_autorise", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "octrois_support",
        sa.Column("ecriture", sa.Boolean, nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("octrois_support", "ecriture")
    op.drop_column("entreprises", "support_autorise")
    op.drop_column("utilisateurs", "operateur_vorpal")
