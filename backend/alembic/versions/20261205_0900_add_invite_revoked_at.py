"""add invite_codes.revoked_at (revoke unused invite codes)

Revision ID: 021
Revises: 020
Create Date: 2026-12-05 09:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "021"
down_revision: Union[str, None] = "020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("invite_codes")}
    if "revoked_at" not in cols:
        op.add_column("invite_codes", sa.Column("revoked_at", sa.TIMESTAMP(), nullable=True))


def downgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("invite_codes")}
    if "revoked_at" in cols:
        op.drop_column("invite_codes", "revoked_at")
