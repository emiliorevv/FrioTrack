"""incidentes y pasos del playbook SOAR (ADR-0013)

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29 00:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0005'
down_revision: str | Sequence[str] | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Crea `incidentes` (uno por alerta de seguridad) e `incidente_pasos`."""
    op.create_table(
        'incidentes',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('alerta_id', sa.Integer(), nullable=False),
        sa.Column('playbook', sa.Text(), nullable=False),
        sa.Column('estado', sa.Text(), nullable=False),
        sa.Column('abierto_en', sa.DateTime(timezone=True), nullable=False),
        sa.Column('cerrado_en', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cerrado_por', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['alerta_id'], ['alertas_seguridad.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('alerta_id'),
    )
    op.create_table(
        'incidente_pasos',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('incidente_id', sa.Integer(), nullable=False),
        sa.Column('orden', sa.Integer(), nullable=False),
        sa.Column('paso', sa.Text(), nullable=False),
        sa.Column('estado', sa.Text(), nullable=False),
        sa.Column('detalle', sa.Text(), nullable=False),
        sa.Column('ts', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['incidente_id'], ['incidentes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        op.f('ix_incidente_pasos_incidente_id'), 'incidente_pasos', ['incidente_id'], unique=False
    )


def downgrade() -> None:
    """Borra las tablas del playbook."""
    op.drop_index(op.f('ix_incidente_pasos_incidente_id'), table_name='incidente_pasos')
    op.drop_table('incidente_pasos')
    op.drop_table('incidentes')
