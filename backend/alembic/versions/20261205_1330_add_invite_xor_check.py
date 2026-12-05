"""enforce mutual exclusion check constraint between used_at and revoked_at

Revision ID: 022
Revises: 021
Create Date: 2026-12-05 13:30:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "022"
down_revision: Union[str, None] = "021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CONSTRAINT = "ck_invite_codes_used_xor_revoked"


def _has_constraint(bind) -> bool:
    if bind.dialect.name == "mysql":
        row = bind.execute(
            sa.text(
                "SELECT 1 FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = 'invite_codes' "
                "AND CONSTRAINT_NAME = :name LIMIT 1"
            ),
            {"name": _CONSTRAINT},
        ).first()
        return row is not None
    checks = sa.inspect(bind).get_check_constraints("invite_codes")
    return any(c.get("name") == _CONSTRAINT for c in checks)


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_constraint(bind):
        op.create_check_constraint(
            _CONSTRAINT,
            "invite_codes",
            "used_at IS NULL OR revoked_at IS NULL",
        )


def downgrade() -> None:
    bind = op.get_bind()
    if _has_constraint(bind):
        if bind.dialect.name == "mysql":
            op.execute(f"ALTER TABLE invite_codes DROP CHECK {_CONSTRAINT}")
        else:
            op.drop_constraint(_CONSTRAINT, "invite_codes", type_="check")
