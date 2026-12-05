from sqlalchemy import CheckConstraint, Column, Integer, String, ForeignKey, TIMESTAMP, UniqueConstraint
from sqlalchemy.orm import backref, relationship
from .base import BaseModel


class InviteCode(BaseModel):
    __tablename__ = "invite_codes"
    __table_args__ = (
        UniqueConstraint("code", name="uq_invite_codes_code"),
        CheckConstraint(
            "used_at IS NULL OR revoked_at IS NULL",
            name="ck_invite_codes_used_xor_revoked",
        ),
    )

    code = Column(String(64), nullable=False, index=True)
    creator_id = Column(
        Integer,
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    used_by_id = Column(
        Integer,
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    used_by_username = Column(String(128), nullable=True)
    used_at = Column(TIMESTAMP, nullable=True)
    revoked_at = Column(TIMESTAMP, nullable=True)

    creator = relationship(
        "Account",
        foreign_keys=[creator_id],
        backref=backref("created_invite_codes", passive_deletes=True),
    )
    used_by = relationship("Account", foreign_keys=[used_by_id], passive_deletes=True)
