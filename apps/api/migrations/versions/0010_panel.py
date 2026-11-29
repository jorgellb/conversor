"""Panel de la cuenta (D-279): horas que cada persona quiere conservar sus resultados.

Revision ID: 0010_panel
Revises: 0009_ciclo_trabajos
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010_panel"
down_revision = "0009_ciclo_trabajos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("profiles", sa.Column("retention_hours", sa.Integer()))


def downgrade() -> None:
    op.drop_column("profiles", "retention_hours")
