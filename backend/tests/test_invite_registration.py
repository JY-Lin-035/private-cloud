"""Comprehensive tests for invite-code registration, mode switching, and dynamic quota."""
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, event
from sqlalchemy.orm import sessionmaker

from app.api.dependencies import get_current_user_id, get_db, get_email_service, get_redis
from app.api.v1 import accounts as accounts_api
from app.api.v1 import settings as settings_api
from app.constants import Identity
from app.models.account import Account
from app.models.base import Base
from app.models.feature_flag import FeatureFlag
from app.models.invite_code import InviteCode
from app.services.feature_flag_service import ALLOWED_FEATURE_KEYS, DEFAULT_FEATURE_STATES, FeatureFlagService

VALID_PW = "StrongPass123!@#"


@pytest.fixture
def env(tmp_path):
    eng = create_engine(
        f"sqlite:///{tmp_path / 'invite_test.sqlite'}",
        connect_args={"check_same_thread": False, "timeout": 10},
    )

    @event.listens_for(eng, "connect")
    def _enable_sqlite_fk(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    Base.metadata.create_all(bind=eng)
    SessionTesting = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    db = SessionTesting()
    for key in ALLOWED_FEATURE_KEYS:
        db.add(
            FeatureFlag(
                key=key,
                enabled=DEFAULT_FEATURE_STATES.get(key, True),
                int_value=1 if key == "invite_only_registration" else None,
                description=key,
            )
        )
    admin = Account(
        name="adminuser",
        password="x",
        email="admin@example.com",
        identity=Identity.ADMIN,
        enable=True,
        email_verified_at=datetime.utcnow(),
    )
    member = Account(
        name="alice1",
        password="x",
        email="alice@example.com",
        identity=Identity.USER,
        enable=True,
        email_verified_at=datetime.utcnow(),
    )
    unverified = Account(
        name="unver1",
        password="x",
        email="unver@example.com",
        identity=Identity.USER,
        enable=True,
        email_verified_at=None,
    )
    db.add_all([admin, member, unverified])
    db.commit()
    db.refresh(admin)
    db.refresh(member)
    db.refresh(unverified)

    state = {"uid": member.id}

    app = FastAPI()
    app.include_router(accounts_api.router)
    app.include_router(settings_api.router)

    def _get_db():
        s = SessionTesting()
        try:
            yield s
        finally:
            s.close()

    rmock = MagicMock()
    rmock.eval.return_value = [1, 0]
    rmock.setex.return_value = True
    rmock.set.return_value = True

    email_mock = MagicMock()

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_redis] = lambda: rmock
    app.dependency_overrides[get_email_service] = lambda: email_mock
    app.dependency_overrides[get_current_user_id] = lambda: state["uid"]

    client = TestClient(app)
    try:
        yield {
            "client": client,
            "Session": SessionTesting,
            "state": state,
            "admin_id": admin.id,
            "member_id": member.id,
            "unverified_id": unverified.id,
        }
    finally:
        db.close()


def _set_invite_only(Session, enabled: bool):
    with Session() as s:
        FeatureFlagService(s).set_enabled("invite_only_registration", enabled)


def _set_quota(Session, limit: int):
    with Session() as s:
        FeatureFlagService(s).set_invite_quota_per_user(limit)


def test_open_mode_allows_blank_and_consumes_optional_invite_permanently(env):
    c = env["client"]
    # 1. Open mode without invite code -> succeeds
    r1 = c.post(
        "/api/accounts/register",
        json={"username": "openuser1", "email": "open1@example.com", "password": VALID_PW},
    )
    assert r1.status_code == 200

    # 2. Member generates 1 invite code
    gen = c.post("/api/accounts/invites")
    assert gen.status_code == 200
    code = gen.json()["invite"]["code"]
    assert code.startswith("MC-")

    # 3. Open mode WITH invite code -> succeeds and consumes the code
    r2 = c.post(
        "/api/accounts/register",
        json={
            "username": "openuser2",
            "email": "open2@example.com",
            "password": VALID_PW,
            "invite_code": f"  {code.lower()}  ",  # case-insensitive + whitespace tolerant
        },
    )
    assert r2.status_code == 200

    # 4. Switch to invite-only mode -> that code MUST remain invalid/consumed!
    _set_invite_only(env["Session"], True)
    r3 = c.post(
        "/api/accounts/register",
        json={
            "username": "openuser3",
            "email": "open3@example.com",
            "password": VALID_PW,
            "invite_code": code,
        },
    )
    assert r3.status_code == 409
    assert r3.json()["detail"] == "邀請碼錯誤"


def test_open_mode_rejects_bogus_invite_code_without_creating_account(env):
    c = env["client"]
    r = c.post(
        "/api/accounts/register",
        json={
            "username": "bogususer",
            "email": "bogus@example.com",
            "password": VALID_PW,
            "invite_code": "MC-XXXX-YYYY-ZZZZ",
        },
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "邀請碼錯誤"
    with env["Session"]() as s:
        assert s.query(Account).filter_by(name="bogususer").first() is None


def test_invite_only_mode_requires_valid_single_use_code_and_preserves_on_conflict(env):
    c = env["client"]
    env["state"]["uid"] = env["admin_id"]
    code = c.post("/api/accounts/invites").json()["invite"]["code"]

    _set_invite_only(env["Session"], True)

    # Missing code -> rejected
    r_missing = c.post(
        "/api/accounts/register",
        json={"username": "guest1", "email": "g1@example.com", "password": VALID_PW},
    )
    assert r_missing.status_code == 409
    assert r_missing.json()["detail"] == "邀請碼錯誤"

    # Duplicate username failure MUST NOT burn the invite code!
    r_dup = c.post(
        "/api/accounts/register",
        json={
            "username": "alice1",
            "email": "unique@example.com",
            "password": VALID_PW,
            "invite_code": code,
        },
    )
    assert r_dup.status_code == 409

    # Now register properly with that exact same invite code -> succeeds!
    r_ok = c.post(
        "/api/accounts/register",
        json={
            "username": "guest1",
            "email": "g1@example.com",
            "password": VALID_PW,
            "invite_code": code,
        },
    )
    assert r_ok.status_code == 200

    # Second person trying the same code -> rejected!
    r_reuse = c.post(
        "/api/accounts/register",
        json={
            "username": "guest2",
            "email": "g2@example.com",
            "password": VALID_PW,
            "invite_code": code,
        },
    )
    assert r_reuse.status_code == 409


def test_dynamic_quota_raise_then_lower_keeps_existing_codes_valid(env):
    c = env["client"]
    env["state"]["uid"] = env["member_id"]

    # Default limit is 1 -> 1st succeeds, 2nd fails
    res1 = c.post("/api/accounts/invites")
    assert res1.status_code == 200
    q1 = res1.json()["quota"]
    assert (q1["generated"], q1["limit"], q1["remaining"], q1["is_admin"]) == (1, 1, 0, False)
    assert c.post("/api/accounts/invites").status_code == 403

    # Admin raises quota to 3 -> member can generate 2 more (total 3)
    _set_quota(env["Session"], 3)
    res2 = c.post("/api/accounts/invites")
    res3 = c.post("/api/accounts/invites")
    assert res2.status_code == 200 and res3.status_code == 200
    assert c.post("/api/accounts/invites").status_code == 403
    code2 = res2.json()["invite"]["code"]
    code3 = res3.json()["invite"]["code"]

    # Admin lowers quota back to 1 -> member cannot generate 4th, but code2 & code3 still work!
    _set_quota(env["Session"], 1)
    listing = c.get("/api/accounts/invites").json()
    ql = listing["quota"]
    assert (ql["generated"], ql["limit"], ql["remaining"], ql["is_admin"]) == (3, 1, 0, False)
    assert c.post("/api/accounts/invites").status_code == 403

    _set_invite_only(env["Session"], True)
    assert (
        c.post(
            "/api/accounts/register",
            json={"username": "invited2", "email": "i2@example.com", "password": VALID_PW, "invite_code": code2},
        ).status_code
        == 200
    )
    assert (
        c.post(
            "/api/accounts/register",
            json={"username": "invited3", "email": "i3@example.com", "password": VALID_PW, "invite_code": code3},
        ).status_code
        == 200
    )


def test_admin_unlimited_and_unverified_blocked_and_deleted_invitee_no_refund(env):
    c = env["client"]

    # Unverified account cannot generate invites
    env["state"]["uid"] = env["unverified_id"]
    assert c.post("/api/accounts/invites").status_code == 403

    # Admin can generate unlimited invites even when quota is 0
    _set_quota(env["Session"], 0)
    env["state"]["uid"] = env["admin_id"]
    for _ in range(3):
        r = c.post("/api/accounts/invites")
        assert r.status_code == 200
        assert r.json()["quota"]["is_admin"] is True

    # Member generates 1 code (quota=1), invitee registers, then invitee row is deleted ->
    # code stays permanently used AND member does NOT get a free refund!
    _set_quota(env["Session"], 1)
    env["state"]["uid"] = env["member_id"]
    code = c.post("/api/accounts/invites").json()["invite"]["code"]
    assert (
        c.post(
            "/api/accounts/register",
            json={"username": "tempuser", "email": "temp@example.com", "password": VALID_PW, "invite_code": code},
        ).status_code
        == 200
    )
    with env["Session"]() as s:
        s.execute(delete(Account).where(Account.name == "tempuser"))
        s.commit()
        inv = s.query(InviteCode).filter_by(code=code).one()
        assert inv.used_by_id is None
        assert inv.used_at is not None
        assert inv.used_by_username == "tempuser"

    # Code still cannot be reused, and member still cannot generate a 2nd code
    _set_invite_only(env["Session"], True)
    assert (
        c.post(
            "/api/accounts/register",
            json={"username": "tempuser2", "email": "temp2@example.com", "password": VALID_PW, "invite_code": code},
        ).status_code
        == 409
    )
    assert c.post("/api/accounts/invites").status_code == 403


def test_code_is_32_chars_and_legacy_format_rejected():
    from app.services.invite_service import generate_invite_code_string, is_valid_invite_format
    code = generate_invite_code_string()
    assert code.startswith("MC-") and len(code.replace("-", "")) == 2 + 32
    assert is_valid_invite_format(code)
    assert not is_valid_invite_format("MC-ABCD-EFGH-JKMN")
    assert not is_valid_invite_format("MC-ABCD-EFGH")


def test_disabled_creator_codes_are_invalid_and_restored_when_reenabled(env):
    c = env["client"]
    env["state"]["uid"] = env["member_id"]
    code = c.post("/api/accounts/invites").json()["invite"]["code"]
    with env["Session"]() as s:
        s.query(Account).filter_by(id=env["member_id"]).update({"enable": False})
        s.commit()
    payload = {"username": "viadisabled", "email": "vd@example.com", "password": VALID_PW, "invite_code": code}
    r = c.post("/api/accounts/register", json=payload)
    assert r.status_code == 409 and r.json()["detail"] == "邀請碼錯誤"
    with env["Session"]() as s:
        s.query(Account).filter_by(id=env["member_id"]).update({"enable": True})
        s.commit()
    assert c.post("/api/accounts/register", json=payload).status_code == 200


def test_revoke_unused_invite_refunds_quota_and_permanently_blocks_revoked_code(env):
    c = env["client"]
    env["state"]["uid"] = env["member_id"]
    created = c.post("/api/accounts/invites").json()["invite"]
    code1, invite_id1 = created["code"], created["id"]

    # At limit=1, cannot create a second code while code1 is active
    assert c.post("/api/accounts/invites").status_code == 403

    # Revoke unused code1 -> succeeds AND refunds quota (generated=0, remaining=1)
    r = c.delete(f"/api/accounts/invites/{invite_id1}")
    assert r.status_code == 200
    body = r.json()
    assert body["invite"]["revoked"] is True
    assert body["quota"]["generated"] == 0
    assert body["quota"]["remaining"] == 1
    assert body["quota"]["revoked"] == 1

    # Revoked code1 CANNOT be used to register in either Open mode or Invite-Only mode!
    payload = {"username": "viarevoked", "email": "vr@example.com", "password": VALID_PW, "invite_code": code1}
    rr_open = c.post("/api/accounts/register", json=payload)
    assert rr_open.status_code == 409 and rr_open.json()["detail"] == "邀請碼錯誤"
    _set_invite_only(env["Session"], True)
    rr_inv = c.post("/api/accounts/register", json=payload)
    assert rr_inv.status_code == 409 and rr_inv.json()["detail"] == "邀請碼錯誤"

    # Double-revoking the same invite is rejected and does NOT create extra quota
    assert c.delete(f"/api/accounts/invites/{invite_id1}").status_code == 409
    assert c.get("/api/accounts/invites").json()["quota"]["remaining"] == 1

    # Member can now mint a fresh code2 with the refunded slot, and code2 works!
    created2 = c.post("/api/accounts/invites")
    assert created2.status_code == 200
    code2 = created2.json()["invite"]["code"]
    assert code2 != code1
    assert c.post("/api/accounts/invites").status_code == 403
    assert (
        c.post(
            "/api/accounts/register",
            json={"username": "validafterrev", "email": "var@example.com", "password": VALID_PW, "invite_code": code2},
        ).status_code
        == 200
    )


def test_cannot_revoke_used_invite_even_after_invitee_deleted_or_foreign_or_disabled(env):
    c = env["client"]
    env["state"]["uid"] = env["member_id"]
    created = c.post("/api/accounts/invites").json()["invite"]
    ok = c.post(
        "/api/accounts/register",
        json={
            "username": "usedrevoke",
            "email": "ur@example.com",
            "password": VALID_PW,
            "invite_code": created["code"],
        },
    )
    assert ok.status_code == 200

    # Used invite cannot be revoked
    r = c.delete(f"/api/accounts/invites/{created['id']}")
    assert r.status_code == 409 and "已被使用" in r.json()["detail"]

    # Delete the invited user's account row -> used_by_id becomes NULL,
    # MUST STILL reject revocation and MUST NOT refund quota!
    with env["Session"]() as s:
        s.execute(delete(Account).where(Account.name == "usedrevoke"))
        s.commit()
    r_after_del = c.delete(f"/api/accounts/invites/{created['id']}")
    assert r_after_del.status_code == 409 and "已被使用" in r_after_del.json()["detail"]
    assert c.get("/api/accounts/invites").json()["quota"]["remaining"] == 0
    assert c.post("/api/accounts/invites").status_code == 403

    # DB-level CHECK constraint rejects setting both used_at and revoked_at simultaneously
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy import update as sa_update

    with env["Session"]() as s:
        with pytest.raises(IntegrityError):
            s.execute(
                sa_update(InviteCode)
                .where(InviteCode.id == created["id"])
                .values(revoked_at=datetime.utcnow())
            )
            s.commit()
        s.rollback()

    # Another user's invite is invisible (404), never revocable
    env["state"]["uid"] = env["admin_id"]
    admin_inv = c.post("/api/accounts/invites").json()["invite"]
    env["state"]["uid"] = env["member_id"]
    assert c.delete(f"/api/accounts/invites/{admin_inv['id']}").status_code == 404
    assert c.delete("/api/accounts/invites/999999").status_code == 404

    # Disabled user cannot revoke their own unused invite
    _set_quota(env["Session"], 2)
    extra_inv = c.post("/api/accounts/invites").json()["invite"]
    with env["Session"]() as s:
        s.query(Account).filter_by(id=env["member_id"]).update({"enable": False})
        s.commit()
    assert c.delete(f"/api/accounts/invites/{extra_inv['id']}").status_code == 403


def test_revoke_churn_rate_cap_prevents_infinite_create_revoke_grinding(env):
    from datetime import timedelta

    c = env["client"]
    env["state"]["uid"] = env["member_id"]

    # With default limit=1, 24h revoke cap is 5: first 5 create->revoke cycles succeed
    for _ in range(5):
        cr = c.post("/api/accounts/invites")
        assert cr.status_code == 200
        inv_id = cr.json()["invite"]["id"]
        rv = c.delete(f"/api/accounts/invites/{inv_id}")
        assert rv.status_code == 200

    # 6th create succeeds (quota=1 is available), but 6th revoke within 24h is throttled (429)!
    cr6 = c.post("/api/accounts/invites")
    assert cr6.status_code == 200
    inv6_id = cr6.json()["invite"]["id"]
    rv6 = c.delete(f"/api/accounts/invites/{inv6_id}")
    assert rv6.status_code == 429
    assert "24 小時內撤銷次數已達上限" in rv6.json()["detail"]

    # Once an older revocation ages past 24h, revoking works again
    with env["Session"]() as s:
        oldest = (
            s.query(InviteCode)
            .filter(InviteCode.creator_id == env["member_id"], InviteCode.revoked_at.is_not(None))
            .first()
        )
        oldest.revoked_at = datetime.utcnow() - timedelta(hours=25)
        s.commit()
    assert c.delete(f"/api/accounts/invites/{inv6_id}").status_code == 200


def test_concurrent_revoke_vs_redeem_race_is_mutually_exclusive(env):
    """When revoke and register race on the exact same unused invite code,
    EXACTLY one succeeds: never both, never neither, and quota matches reality."""
    from concurrent.futures import ThreadPoolExecutor

    _set_invite_only(env["Session"], True)
    _set_quota(env["Session"], 10)
    c = env["client"]

    for i in range(6):
        env["state"]["uid"] = env["member_id"]
        inv = c.post("/api/accounts/invites").json()["invite"]
        code, inv_id = inv["code"], inv["id"]

        def do_register():
            return c.post(
                "/api/accounts/register",
                json={
                    "username": f"racer{i}user",
                    "email": f"racer{i}@example.com",
                    "password": VALID_PW,
                    "invite_code": code,
                },
            )

        def do_revoke():
            return c.delete(f"/api/accounts/invites/{inv_id}")

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_reg = pool.submit(do_register)
            f_rev = pool.submit(do_revoke)
            r_reg = f_reg.result()
            r_rev = f_rev.result()

        reg_ok = r_reg.status_code == 200
        rev_ok = r_rev.status_code == 200
        # Strictly mutually exclusive!
        assert reg_ok ^ rev_ok, f"iter={i} reg={r_reg.status_code} rev={r_rev.status_code}"

        with env["Session"]() as s:
            row = s.get(InviteCode, inv_id)
            acct = s.query(Account).filter_by(name=f"racer{i}user").first()
            if reg_ok:
                assert acct is not None
                assert row.used_at is not None and row.revoked_at is None
                assert r_rev.status_code == 409
            else:
                assert acct is None
                assert row.revoked_at is not None and row.used_at is None
                assert r_reg.status_code == 409


def test_verify_email_endpoint_returns_utf8_html_for_browsers_and_utf8_json_for_api(monkeypatch):
    from app import main as app_main

    monkeypatch.setattr(app_main, "SessionLocal", lambda: MagicMock())

    class _StubSvc:
        def __init__(self, _db, _redis):
            pass

        def verify_email(self, uid, h, sig):
            if uid == 1 and h == "ok":
                return {"message": "Email verified successfully.", "stateCode": 200}
            return {"error": "驗證連結無效或已過期", "stateCode": 403}

    monkeypatch.setattr("app.services.account_service.AccountService", _StubSvc)

    client = TestClient(app_main.app)

    # 1. Browser navigation (Accept: text/html) -> UTF-8 HTML page (no mojibake!)
    r_fail_html = client.get("/api/email/verify/99/bad?signature=x", headers={"Accept": "text/html,application/xhtml+xml"})
    assert r_fail_html.status_code == 403
    assert "charset=utf-8" in r_fail_html.headers["content-type"].lower()
    assert '<meta charset="utf-8"' in r_fail_html.text
    assert "驗證連結無效或已過期" in r_fail_html.text
    assert "前往登入頁" in r_fail_html.text

    r_ok_html = client.get("/api/email/verify/1/ok?signature=x", headers={"Accept": "text/html"})
    assert r_ok_html.status_code == 200
    assert "charset=utf-8" in r_ok_html.headers["content-type"].lower()
    assert "電子信箱驗證成功" in r_ok_html.text

    # 2. Programmatic / API caller -> explicit charset=utf-8 JSON
    r_fail_json = client.get("/api/email/verify/99/bad", headers={"Accept": "application/json"})
    assert r_fail_json.status_code == 403
    assert "charset=utf-8" in r_fail_json.headers["content-type"].lower()
    assert r_fail_json.json() == {"error": "驗證連結無效或已過期"}
