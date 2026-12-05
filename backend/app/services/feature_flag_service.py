from typing import Optional
from app.database import SessionLocal
from app.models.feature_flag import FeatureFlag
from app.repositories.feature_flag_repository import FeatureFlagRepository

ALLOWED_FEATURE_KEYS = (
    "allow_registration",
    "invite_only_registration",
    "enable_verification_email",
    "enable_auth_code_email",
    "enable_file_preview",
)

DEFAULT_FEATURE_STATES = {
    "invite_only_registration": False,
    "enable_file_preview": False,
}

DEFAULT_INVITE_QUOTA = 1
MAX_INVITE_QUOTA = 1000

# flags readable by any signed-in user (drives FileOpener visibility)
AUTHED_FEATURE_KEYS = (
    "enable_file_preview",
)

PUBLIC_FEATURE_KEYS = (
    "allow_registration",
    "invite_only_registration",
    "enable_verification_email",
)


class FeatureFlagService:
    def __init__(self, db):
        self.db = db
        self.repo = FeatureFlagRepository(db)

    def is_enabled(self, key: str, default: Optional[bool] = None) -> bool:
        """Read a flag; unknown key falls back to explicit default or key preset."""
        flag = self.repo.get_by_key(key)
        if flag is not None:
            return bool(flag.enabled)
        if default is not None:
            return default
        return DEFAULT_FEATURE_STATES.get(key, True)

    def effective_enabled(self, key: str) -> bool:
        """Effective state after derived links.

        Closing registration also disables registration-dependent flags
        (verification email & invite-only toggle) without touching stored values.
        """
        enabled = self.is_enabled(key)
        if key in ("enable_verification_email", "invite_only_registration"):
            return enabled and self.is_enabled("allow_registration")
        return enabled

    def set_enabled(self, key: str, enabled: bool):
        if key not in ALLOWED_FEATURE_KEYS:
            raise ValueError(f"Unknown feature key: {key}")
        return self.repo.set_enabled(key, enabled)

    def get_invite_quota_per_user(self) -> int:
        """Dynamic per-user lifetime invite generation quota (default 1)."""
        flag = self.repo.get_by_key("invite_only_registration")
        if flag is not None and flag.int_value is not None:
            return max(0, int(flag.int_value))
        return DEFAULT_INVITE_QUOTA

    def set_invite_quota_per_user(self, limit: int) -> int:
        if not isinstance(limit, int) or isinstance(limit, bool) or not (0 <= limit <= MAX_INVITE_QUOTA):
            raise ValueError("邀請碼組數上限必須介於 0 到 1000 之間")
        flag = self.repo.get_by_key("invite_only_registration")
        if flag is None:
            flag = FeatureFlag(
                key="invite_only_registration",
                enabled=False,
                int_value=limit,
                description="僅限受邀註冊（關閉時邀請碼為選填，使用後仍會核銷）",
            )
            self.db.add(flag)
        else:
            flag.int_value = limit
        self.db.commit()
        self.db.refresh(flag)
        return int(flag.int_value)

    def list_flags(self):
        return self.repo.list_all()

    def public_flags(self) -> dict:
        """Flags safe to expose to anonymous visitors (effective values)."""
        return {key: self.effective_enabled(key) for key in PUBLIC_FEATURE_KEYS}


def is_feature_enabled(key: str, default: Optional[bool] = None) -> bool:
    """Self-contained flag check for callers without a request session."""
    db = SessionLocal()
    try:
        return FeatureFlagService(db).is_enabled(key, default)
    finally:
        db.close()
