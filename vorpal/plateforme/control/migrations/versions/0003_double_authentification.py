"""Double authentification TOTP et codes de secours (brique B5, additive).

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "roles",
        sa.Column("exige_2fa", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "facteurs_totp",
        sa.Column("utilisateur_id", sa.String(36), primary_key=True),
        sa.Column("secret_chiffre", sa.Text, nullable=False),
        sa.Column("actif", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("derniere_etape", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column(
            "cree_le", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("active_le", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["utilisateur_id"],
            ["utilisateurs.id"],
            name="fk_facteurs_totp_utilisateur_id",
            ondelete="CASCADE",
        ),
    )
    op.create_table(
        "codes_secours",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("utilisateur_id", sa.String(36), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("utilise_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "cree_le", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["utilisateur_id"],
            ["utilisateurs.id"],
            name="fk_codes_secours_utilisateur_id",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "utilisateur_id", "code_hash", name="uq_codes_secours_utilisateur_hash"
        ),
    )


def downgrade() -> None:
    op.drop_table("codes_secours")
    op.drop_table("facteurs_totp")
    op.drop_column("roles", "exige_2fa")
