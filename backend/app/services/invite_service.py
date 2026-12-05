import hmac
import re
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.constants import HTTPStatus, Identity
from app.models.account import Account
from app.models.invite_code import InviteCode
from app.services.feature_flag_service import FeatureFlagService

# Unambiguous uppercase alphanumeric alphabet (excludes 0, O, 1, I, L)
# 32 random chars = 31^32 ≈ 1.7e47 (~158 bits of CSPRNG entropy).
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_GROUP = rf"[{_ALPHABET}]{{4}}"
_INVITE_CODE_RE = re.compile(rf"^MC-{_GROUP}(?:-{_GROUP}){{7}}$")

# Anti-churn / anti-grinding window: limits how many unused invites a non-admin
# account can revoke within a rolling 24h window so create->revoke loops cannot
# bloat the database or farm vanity codes, while keeping normal human recovery painless.
REVOKE_WINDOW_HOURS = 24
MAX_REVOKED_HISTORY_DISPLAY = 20


def max_revokes_per_window(quota_limit: int) -> int:
    return max(5, min(20, max(0, int(quota_limit)) * 2))


def normalize_invite_code(raw: Optional[str]) -> str:
    """Canonical form for invite code lookup (trimmed, ASCII uppercase)."""
    return (raw or "").strip().upper()


def is_valid_invite_format(code: str) -> bool:
    """Strict ASCII format check to reject malformed/Unicode-confusable strings before SQL."""
    return bool(code) and code.isascii() and bool(_INVITE_CODE_RE.fullmatch(code))


def constant_time_code_match(stored_code: str, candidate_code: str) -> bool:
    """Constant-time ASCII comparison to avoid MySQL collation quirks or timing leaks."""
    if not (stored_code and candidate_code and stored_code.isascii() and candidate_code.isascii()):
        return False
    return hmac.compare_digest(stored_code.encode("ascii"), candidate_code.encode("ascii"))


def generate_invite_code_string() -> str:
    """Generate a 32-char invite code: MC- plus 8 groups of 4 (e.g. MC-XXXX-...-XXXX)."""
    groups = ["".join(secrets.choice(_ALPHABET) for _ in range(4)) for _ in range(8)]
    return "MC-" + "-".join(groups)


def _serialize_invite(row: InviteCode) -> Dict[str, Any]:
    return {
        "id": row.id,
        "code": row.code,
        "used": row.used_at is not None,
        "revoked": row.revoked_at is not None and row.used_at is None,
        "revoked_at": (row.revoked_at.isoformat() + "Z") if (row.revoked_at and row.used_at is None) else None,
        "used_by_username": row.used_by_username,
        "used_at": (row.used_at.isoformat() + "Z") if row.used_at else None,
        "created_at": (row.created_at.isoformat() + "Z") if row.created_at else None,
    }


class InviteService:
    def __init__(self, db: Session):
        self.db = db

    def _compute_quota(
        self,
        user_id: int,
        is_admin: bool,
        limit: Optional[int],
        *,
        locking: bool = False,
    ) -> Dict[str, Any]:
        """Compute authoritative quota occupancy from row states.

        - Used rows (`used_at IS NOT NULL`) permanently consume 1 slot forever.
        - Unused & unrevoked rows (`used_at IS NULL AND revoked_at IS NULL`) consume 1 slot.
        - Unused & revoked rows (`used_at IS NULL AND revoked_at IS NOT NULL`) refund their slot.
        When `locking=True`, performs a locking current read (`FOR UPDATE`) so MySQL
        REPEATABLE READ never sees a stale MVCC snapshot across concurrent mutations.
        """
        stmt = select(InviteCode.used_at, InviteCode.revoked_at).where(
            InviteCode.creator_id == user_id
        )
        if locking:
            stmt = stmt.with_for_update()
        states = self.db.execute(stmt).all()

        cutoff = datetime.utcnow() - timedelta(hours=REVOKE_WINDOW_HOURS)
        used_count = 0
        active_count = 0
        revoked_count = 0
        recent_revokes = 0

        for used_at, revoked_at in states:
            if used_at is not None:
                used_count += 1
            elif revoked_at is None:
                active_count += 1
            else:
                revoked_count += 1
                if revoked_at >= cutoff:
                    recent_revokes += 1

        occupied = used_count + active_count
        remaining = None if is_admin else max(0, int(limit) - occupied)
        rev_limit = None if is_admin else max_revokes_per_window(int(limit))
        rev_remaining = None if is_admin else max(0, int(rev_limit) - recent_revokes)

        return {
            "generated": occupied,  # active + used (backward-compatible key for occupied quota)
            "used": used_count,
            "active": active_count,
            "revoked": revoked_count,
            "limit": limit,
            "remaining": remaining,
            "revoke_limit_24h": rev_limit,
            "revoke_remaining_24h": rev_remaining,
            "is_admin": is_admin,
        }

    def list_for_user(self, user_id: int) -> Dict[str, Any]:
        account = self.db.get(Account, user_id)
        if not account or account.delete_date is not None:
            return {"error": "帳號不存在", "stateCode": HTTPStatus.NOT_FOUND}

        is_admin = account.identity == Identity.ADMIN
        limit = None if is_admin else FeatureFlagService(self.db).get_invite_quota_per_user()
        quota = self._compute_quota(user_id, is_admin, limit, locking=False)

        non_revoked_rows = list(
            self.db.execute(
                select(InviteCode)
                .where(
                    InviteCode.creator_id == user_id,
                    (InviteCode.used_at.is_not(None)) | (InviteCode.revoked_at.is_(None)),
                )
                .order_by(InviteCode.id.desc())
            ).scalars().all()
        )
        revoked_rows = list(
            self.db.execute(
                select(InviteCode)
                .where(
                    InviteCode.creator_id == user_id,
                    InviteCode.used_at.is_(None),
                    InviteCode.revoked_at.is_not(None),
                )
                .order_by(InviteCode.id.desc())
                .limit(MAX_REVOKED_HISTORY_DISPLAY)
            ).scalars().all()
        )
        merged = sorted(non_revoked_rows + revoked_rows, key=lambda r: r.id, reverse=True)

        return {
            "quota": quota,
            "invites": [_serialize_invite(r) for r in merged],
        }

    def create_for_user(self, user_id: int, client_ip: Optional[str] = None) -> Dict[str, Any]:
        # Strict lock order: Account (X) -> InviteCode (X)
        account = self.db.execute(
            select(Account).where(Account.id == user_id).with_for_update()
        ).scalar_one_or_none()

        if not account or account.delete_date is not None:
            self.db.rollback()
            return {"error": "帳號不存在", "stateCode": HTTPStatus.NOT_FOUND}
        if not account.enable:
            self.db.rollback()
            return {"error": "帳號目前已停用，無法生成邀請碼", "stateCode": HTTPStatus.FORBIDDEN}

        is_admin = account.identity == Identity.ADMIN
        if not is_admin and not account.email_verified_at:
            self.db.rollback()
            return {"error": "請先完成電子信箱驗證後再生成邀請碼", "stateCode": HTTPStatus.FORBIDDEN}

        limit = None if is_admin else FeatureFlagService(self.db).get_invite_quota_per_user()
        quota_before = self._compute_quota(user_id, is_admin, limit, locking=True)
        occupied = quota_before["generated"]

        if not is_admin and occupied >= int(limit):
            self.db.rollback()
            return {
                "error": f"已達邀請碼上限（目前已佔用 {occupied} 組，上限 {limit} 組）",
                "stateCode": HTTPStatus.FORBIDDEN,
            }

        code = None
        for _ in range(8):
            candidate = generate_invite_code_string()
            exists = self.db.execute(
                select(InviteCode.id).where(InviteCode.code == candidate)
            ).scalar_one_or_none()
            if exists is None:
                code = candidate
                break
        if not code:
            self.db.rollback()
            return {"error": "邀請碼生成失敗，請稍後再試", "stateCode": HTTPStatus.INTERNAL_SERVER_ERROR}

        invite = InviteCode(code=code, creator_id=user_id)
        self.db.add(invite)
        self.db.commit()
        self.db.refresh(invite)

        quota_after = self._compute_quota(user_id, is_admin, limit, locking=False)
        try:
            from app.utils.security_log import write_event
            write_event(
                "invite_create",
                client_ip,
                account.name,
                code[:7] + "…",
                f"occupied={quota_after['generated']}/{limit if limit is not None else 'inf'}",
            )
        except Exception:
            pass

        return {
            "invite": _serialize_invite(invite),
            "quota": quota_after,
        }

    def revoke_for_user(self, user_id: int, invite_id: int, client_ip: Optional[str] = None) -> Dict[str, Any]:
        """Revoke one of the caller's own UNUSED invite codes and refund its quota slot.

        Safety & anti-abuse guarantees:
          1. Strict lock hierarchy: Account (X-lock) -> InviteCode (X-lock), preventing
             deadlocks against concurrent registration (`Account FOR SHARE -> InviteCode X-lock`)
             and serializing against concurrent `create_for_user`.
          2. Used invites (`used_at IS NOT NULL`, even if invitee was later deleted) can NEVER
             be revoked or refunded.
          3. Rolling 24h revocation cap stops automated `create -> revoke` grinding / DB bloat.
        """
        account = self.db.execute(
            select(Account).where(Account.id == user_id).with_for_update()
        ).scalar_one_or_none()

        if not account or account.delete_date is not None:
            self.db.rollback()
            return {"error": "帳號不存在", "stateCode": HTTPStatus.NOT_FOUND}
        if not account.enable:
            self.db.rollback()
            return {"error": "帳號目前已停用，無法操作邀請碼", "stateCode": HTTPStatus.FORBIDDEN}

        row = self.db.execute(
            select(InviteCode)
            .where(InviteCode.id == invite_id, InviteCode.creator_id == user_id)
            .with_for_update()
        ).scalar_one_or_none()
        if row is None:
            self.db.rollback()
            return {"error": "找不到此邀請碼", "stateCode": HTTPStatus.NOT_FOUND}
        if row.used_at is not None:
            self.db.rollback()
            return {"error": "此邀請碼已被使用，無法撤銷", "stateCode": HTTPStatus.CONFLICT}
        if row.revoked_at is not None:
            self.db.rollback()
            return {"error": "此邀請碼已撤銷", "stateCode": HTTPStatus.CONFLICT}

        is_admin = account.identity == Identity.ADMIN
        limit = None if is_admin else FeatureFlagService(self.db).get_invite_quota_per_user()
        quota_before = self._compute_quota(user_id, is_admin, limit, locking=True)

        actor_name = account.name
        code_prefix = row.code[:7] + "…"

        if not is_admin and (quota_before["revoke_remaining_24h"] or 0) <= 0:
            rev_cap = quota_before["revoke_limit_24h"]
            self.db.rollback()
            try:
                from app.utils.security_log import write_event
                write_event(
                    "invite_revoke_throttled",
                    client_ip,
                    actor_name,
                    code_prefix,
                    f"24h_cap={rev_cap}",
                )
            except Exception:
                pass
            return {
                "error": f"24 小時內撤銷次數已達上限（{rev_cap} 次），請稍後再試",
                "stateCode": HTTPStatus.TOO_MANY_REQUESTS,
            }

        now = datetime.utcnow()
        res = self.db.execute(
            update(InviteCode)
            .where(
                InviteCode.id == invite_id,
                InviteCode.creator_id == user_id,
                InviteCode.used_at.is_(None),
                InviteCode.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        if res.rowcount != 1:
            self.db.rollback()
            self.db.expire_all()
            fresh = self.db.get(InviteCode, invite_id)
            if fresh is not None and fresh.used_at is not None:
                return {"error": "此邀請碼已被使用，無法撤銷", "stateCode": HTTPStatus.CONFLICT}
            return {"error": "此邀請碼已撤銷", "stateCode": HTTPStatus.CONFLICT}

        self.db.commit()
        self.db.expire_all()

        updated_row = self.db.get(InviteCode, invite_id)
        quota_after = self._compute_quota(user_id, is_admin, limit, locking=False)

        try:
            from app.utils.security_log import write_event
            write_event(
                "invite_revoke",
                client_ip,
                actor_name,
                code_prefix,
                f"occupied={quota_after['generated']}/{limit if limit is not None else 'inf'}",
            )
        except Exception:
            pass

        return {
            "invite": _serialize_invite(updated_row),
            "quota": quota_after,
        }
