"""merge pre-tender and post-tender migrations

Revision ID: 8ef7fe75ceab
Revises: d1e2f3a4b5c6, d8f1a9b2c3e4
Create Date: 2026-12-10 15:46:24.624043

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = '8ef7fe75ceab'
down_revision: Union[str, None] = ('d1e2f3a4b5c6', 'd8f1a9b2c3e4')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
