"""Ciclo de vida de los trabajos (D-277): plan con el que se aceptó cada uno, índices y limpieza de lo ya caducado.

De los trabajos caducados solo deben quedar metadatos (herramienta, fecha, tamaño y estado): aquí se borran los nombres de
archivo y las opciones de los que caducaron antes de que `cleanup_expired` lo hiciera.

Revision ID: 0009_ciclo_trabajos
Revises: 0008_pagos_paypal
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009_ciclo_trabajos"
down_revision = "0008_pagos_paypal"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("plan_id", sa.String(16)))
    op.create_index("ix_jobs_created", "jobs", ["created_at"])
    op.create_index("ix_shares_owner", "shares", ["owner_id"])
    op.create_index("ix_shares_expires", "shares", ["expires_at"])
    op.execute("DELETE FROM job_outputs USING jobs WHERE jobs.id = job_outputs.job_id AND jobs.status = 'expired'")
    op.execute("UPDATE job_inputs SET name = '', path = '', sha256 = '' FROM jobs WHERE jobs.id = job_inputs.job_id AND jobs.status = 'expired'")
    op.execute("UPDATE jobs SET options = '{}'::jsonb, message = NULL WHERE status = 'expired'")


def downgrade() -> None:
    op.drop_index("ix_shares_expires", "shares")
    op.drop_index("ix_shares_owner", "shares")
    op.drop_index("ix_jobs_created", "jobs")
    op.drop_column("jobs", "plan_id")
