"""add structured item and form details to administrative approvals

Revision ID: f4a9d1c2e7b0
Revises: c9d4e8f2a1b3
Create Date: 2026-12-10
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'f4a9d1c2e7b0'
down_revision: Union[str, None] = 'c9d4e8f2a1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if 'administrative_approvals' not in sa.inspect(bind).get_table_names():
        return
    existing = {column['name'] for column in sa.inspect(bind).get_columns('administrative_approvals')}
    additions = [
        ('item_details', sa.JSON(), True),
        ('form_details', sa.JSON(), True),
        ('laboratory_office', sa.String(length=255), True),
        ('nature_of_item', sa.String(length=30), True),
        ('bog_resolution_number', sa.String(length=255), True),
        ('fc_resolution_number', sa.String(length=255), True),
        ('basis_of_estimation', sa.String(length=50), True),
        ('estimated_amount', sa.Float(), True),
    ]
    for name, column_type, nullable in additions:
        if name not in existing:
            op.add_column('administrative_approvals', sa.Column(name, column_type, nullable=nullable))


def downgrade() -> None:
    for name in ('estimated_amount', 'basis_of_estimation', 'fc_resolution_number',
                 'bog_resolution_number', 'nature_of_item', 'laboratory_office',
                 'form_details', 'item_details'):
        op.drop_column('administrative_approvals', name)
