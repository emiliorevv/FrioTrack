"""envío de mermas al ERP simulado (ADR-0012)

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29 00:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0006'
down_revision: str | Sequence[str] | None = '0005'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Agrega el estado del envío al ERP en `lotes` (outbox de mermas)."""
    op.add_column('lotes', sa.Column('erp_estado', sa.Text(), nullable=True))
    op.add_column('lotes', sa.Column('erp_referencia', sa.Text(), nullable=True))
    op.add_column(
        'lotes',
        sa.Column('erp_intentos', sa.Integer(), nullable=False, server_default=sa.text('0')),
    )
    op.add_column(
        'lotes', sa.Column('erp_sincronizado_en', sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    """Quita las columnas del envío al ERP."""
    op.drop_column('lotes', 'erp_sincronizado_en')
    op.drop_column('lotes', 'erp_intentos')
    op.drop_column('lotes', 'erp_referencia')
    op.drop_column('lotes', 'erp_estado')
