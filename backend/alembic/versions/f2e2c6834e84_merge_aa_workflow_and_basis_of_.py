"""merge aa workflow and basis_of_estimation heads

Revision ID: f2e2c6834e84
Revises: g1h2i3j4k5l6
Create Date: 2026-12-28 06:04:28.541702

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = 'f2e2c6834e84'
down_revision: Union[str, None] = 'g1h2i3j4k5l6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
