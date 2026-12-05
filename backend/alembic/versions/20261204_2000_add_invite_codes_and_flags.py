"""add invite_codes table and invite_only_registration feature flag

Revision ID: 019
Revises: 018
Create Date: 2026-12-04 20:00:00
"""
from datetime import datetime
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "019"
down_revision: Union[str, None] = "018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FLAGS = sa.table(
    "feature_flags",
    sa.column("key", sa.String),
    sa.column("enabled", sa.Boolean),
    sa.column("int_value", sa.Integer),
    sa.column("description", sa.String),
    sa.column("created_at", sa.DateTime),
    sa.column("updated_at", sa.DateTime),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()

    if "invite_codes" not in tables:
        op.create_table(
            "invite_codes",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("code", sa.String(length=32), nullable=False),
            sa.Column("creator_id", sa.Integer(), nullable=False),
            sa.Column("used_by_id", sa.Integer(), nullable=True),
            sa.Column("used_by_username", sa.String(length=128), nullable=True),
            sa.Column("used_at", sa.TIMESTAMP(), nullable=True),
            sa.Column("created_at", sa.TIMESTAMP(), nullable=False),
            sa.Column("updated_at", sa.TIMESTAMP(), nullable=False),
            sa.ForeignKeyConstraint(["creator_id"], ["accounts.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["used_by_id"], ["accounts.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("code", name="uq_invite_codes_code"),
        )
        op.create_index("ix_invite_codes_code", "invite_codes", ["code"], unique=False)
        op.create_index("ix_invite_codes_creator_id", "invite_codes", ["creator_id"], unique=False)
        op.create_index("ix_invite_codes_used_by_id", "invite_codes", ["used_by_id"], unique=False)

    if "feature_flags" in tables:
        ff_cols = {c["name"] for c in inspector.get_columns("feature_flags")}
        if "int_value" not in ff_cols:
            op.add_column("feature_flags", sa.Column("int_value", sa.Integer(), nullable=True))

        existing = bind.execute(
            sa.select(_FLAGS.c.key).where(_FLAGS.c.key == "invite_only_registration")
        ).scalar_one_or_none()
        if existing is None:
            now = datetime.utcnow()
            op.bulk_insert(
                _FLAGS,
                [
                    {
                        "key": "invite_only_registration",
                        "enabled": False,
                        "int_value": 1,
                        "description": "僅限受邀註冊（關閉時邀請碼為選填，使用後仍會核銷）",
                        "created_at": now,
                        "updated_at": now,
                    }
                ],
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()

    if "feature_flags" in tables:
        op.execute(_FLAGS.delete().where(_FLAGS.c.key == "invite_only_registration"))
        ff_cols = {c["name"] for c in inspector.get_columns("feature_flags")}
        if "int_value" in ff_cols:
            op.drop_column("feature_flags", "int_value")

    if "invite_codes" in tables:
        op.drop_table("invite_codes")
