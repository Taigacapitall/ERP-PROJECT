"""Migrations multi-entreprises (brique C4, additive) : ``tenant_migrations`` et ``entreprises.maintenance``.

Revision ID: 0007
Revises: 0006

La descente supprime le suivi des migrations et le drapeau de maintenance, rien d'autre. Elle ne
revient pas sur le schéma des bases d'entreprise.
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "entreprises",
        sa.Column("maintenance", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "tenant_migrations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("execution_id", sa.String(36), nullable=False),
        sa.Column(
            "entreprise_id",
            sa.String(36),
            sa.ForeignKey(
                "entreprises.id", name="fk_tenant_migrations_entreprise_id", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("module", sa.String(128), nullable=False),
        sa.Column("version_avant", sa.Integer, nullable=True),
        sa.Column("version_apres", sa.Integer, nullable=True),
        sa.Column("statut", sa.String(20), nullable=False),
        sa.Column("erreur", sa.Text, nullable=True),
        sa.Column("debut_le", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("fin_le", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "statut IN ('en_cours', 'reussie', 'inchangee', 'echouee', 'ignoree')",
            name="ck_tenant_migrations_statut_valide",
        ),
    )
    op.create_index(
        "ix_tenant_migrations_entreprise_id_debut_le",
        "tenant_migrations",
        ["entreprise_id", "debut_le"],
    )


def downgrade() -> None:
    op.drop_index("ix_tenant_migrations_entreprise_id_debut_le", table_name="tenant_migrations")
    op.drop_table("tenant_migrations")
    op.drop_column("entreprises", "maintenance")
