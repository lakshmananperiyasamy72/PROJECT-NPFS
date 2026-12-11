"""Merge institutional workflow correction and supporting approval referrals heads

Revision ID: a9b8c7d6e5f4
Revises: b9d2e4f6a8c1, e2f3a4b5c6d7, c8d9e0f1a2b3
Create Date: 2026-12-11 11:01:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "a9b8c7d6e5f4"
down_revision: Union[str, Sequence[str], None] = ("b9d2e4f6a8c1", "e2f3a4b5c6d7", "c8d9e0f1a2b3")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
