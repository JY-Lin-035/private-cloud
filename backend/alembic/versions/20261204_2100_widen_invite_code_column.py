"""widen invite_codes.code to 64 chars (32-char invite codes)

Revision ID: 020
Revises: 019
Create Date: 2026-12-04 21:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "020"
down_revision: Union[str, None] = "019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "invite_codes", "code",
        existing_type=sa.String(length=32), type_=sa.String(length=64),
        existing_nullable=False,
    )


def downgrade() -> None:
    # Only safe while no 32-char code exists; pre-existing legacy codes are 17 chars.
    op.execute("DELETE FROM invite_codes WHERE CHAR_LENGTH(code) > 32")
    op.alter_column(
        "invite_codes", "code",
        existing_type=sa.String(length=64), type_=sa.String(length=32),
        existing_nullable=False,
    )
