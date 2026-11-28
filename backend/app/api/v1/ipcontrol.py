"""Admin API for IP / account traffic controls (slow-lane & block ladder).

Privacy policy: full IPs and account ids never leave the server —
list/create responses carry masked IP + numeric rule id; full data lives
only in security.log.
"""
from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, StrictInt
from sqlalchemy import delete, select
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.api.dependencies import get_db, require_admin
from app.config import settings
from app.models.account import Account
from app.models.file import File
from app.models.folder import Folder
from app.constants import Identity
from app.models.ip_control import IpControl
from app.services import security_engine as sec
from app.services import control_recovery, security_policy
from app.utils import logger as log
from app.utils.client_ip import request_client_ip
from app.utils.security_log import write_event

router = APIRouter(prefix="/api/ipcontrol", tags=["ipcontrol"])
logger = log.get_logger("ipcontrol_api.log")

_MIN_V4_CIDR, _MIN_V6_CIDR = 8, 20  # block-ladder blast-radius guards (R20b)


def _canonical_rule_ip(raw: Optional[str]) -> str:
    """Validate + canonicalize an admin-supplied IP or CIDR (R20b): bare IPs
    become compressed-literal (kills case/zero-padded variants that silently
    defeated exact matching); CIDRs are accepted, de-scoped (strict=False) and
    width-guarded so one row can never blanket the internet."""
    import ipaddress
    s = (raw or "").strip()
    if not s:
        raise HTTPException(status_code=400, detail="IP 格式不正確")
    try:
        if "/" in s:
            net = ipaddress.ip_network(s, strict=False)
            if (net.version == 4 and net.prefixlen < _MIN_V4_CIDR) or \
               (net.version == 6 and net.prefixlen < _MIN_V6_CIDR):
                raise HTTPException(status_code=400,
                                    detail=f"範圍過大（v4 至少 /{_MIN_V4_CIDR}、v6 至少 /{_MIN_V6_CIDR}）：{net}")
            return str(net)
        return ipaddress.ip_address(s).compressed
    except ValueError:
        raise HTTPException(status_code=400, detail="IP 格式不正確")


def _ipactor_host(key: str) -> str:
    return key.split(":", 1)[1] if ":" in key else key


def _host_in(host: str, net):
    import ipaddress
    try:
        return ipaddress.ip_address(host) in net
    except ValueError:
        return False


def _link_recent_accounts(db: Session, rule: IpControl, raw_ip: str):
    """One-click blast-radius escalation: mirror an IP rule onto every account
    seen acting from that address (user-scope rules are family-agnostic, so
    this is the dual-stack / dynamic-IP-proof knob). Dedupes live user rules
    with the same scope."""
    import ipaddress
    from redis import Redis
    try:
        r = Redis.from_url(settings.REDIS_URL)
        uids = set()
        # ipActors keys are bare normalized addresses; a single-host rule
        # (/32, /128 or plain IP) maps to exactly one key, broader CIDRs are
        # matched by membership over the (short-lived, small) key space.
        try:
            net = ipaddress.ip_network((rule.ip or "").strip(), strict=False)
            bare = str(net.network_address) if net.num_addresses == 1 else None
        except ValueError:
            net, bare = None, (rule.ip or "").strip()
        if bare is not None:
            pool = [f"ipActors:{bare}"]
        else:
            pool = [k.decode() if isinstance(k, bytes) else k
                    for k in r.scan_iter("ipActors:*")]
            if net is not None:
                pool = [k for k in pool
                        if _host_in(_ipactor_host(k), net)]
        for key in pool:
            for k in (r.hgetall(key) or {}).keys():
                try:
                    uids.add(int(k.decode() if isinstance(k, bytes) else k))
                except ValueError:
                    pass
    except Exception:
        uids = set()
    if not uids:
        return []
    existing = {
        u for (u,) in db.execute(select(IpControl.user_id).where(
            IpControl.subject_type == "user", IpControl.user_id.in_(uids),
            IpControl.scope == rule.scope,
            IpControl.expires_at.is_(None) | (IpControl.expires_at > datetime.utcnow()),
        )).all() if u
    }
    linked = []
    for uid in sorted(uids - existing):
        acct = db.get(Account, uid)
        if not acct or acct.identity == Identity.ADMIN:
            continue
        db.add(IpControl(
            subject_type="user", ip=None, token=None, user_id=uid, username=acct.name,
            action=rule.action, scope=rule.scope, direction=rule.direction,
            delay_ms=rule.delay_ms, upload_kbps=rule.upload_kbps, download_kbps=rule.download_kbps,
            reason=f"linked from rule#{rule.id}", auto=False, created_by=rule.created_by,
            expires_at=rule.expires_at,
        ))
        linked.append(acct.name)
    return linked


def _parse_abs_expires(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise HTTPException(status_code=400, detail="到期時間格式不正確")
    if dt.tzinfo is not None:
        dt = (dt - dt.utcoffset()).replace(tzinfo=None)
    return dt


class ControlCreate(BaseModel):
    subject_type: str  # ip | ip_token | user
    ip: Optional[str] = None
    token: Optional[str] = None
    username: Optional[str] = None
    action: str = "slow"          # slow | block
    scope: str = "transfer"       # transfer | full
    direction: str = "both"       # up | down | both
    delay_ms: Optional[int] = None
    upload_kbps: Optional[int] = None
    download_kbps: Optional[int] = None
    expires_in_hours: Optional[int] = None  # None = indefinite
    expires_at: Optional[str] = None        # absolute local datetime, beats expires_in_hours
    reason: Optional[str] = None
    also_block_accounts: bool = False       # R20b: mirror onto accounts recently seen at this IP (ip rules only)


class ControlUpdate(BaseModel):
    action: Optional[str] = None
    scope: Optional[str] = None
    direction: Optional[str] = None
    delay_ms: Optional[int] = None
    upload_kbps: Optional[int] = None
    download_kbps: Optional[int] = None
    expires_in_hours: Optional[int] = -1  # -1 = keep, null -> set indefinite
    expires_at: Optional[str] = None      # absolute local datetime, beats expires_in_hours
    reason: Optional[str] = None


def _serialize(r: IpControl, actors=None):
    return {
        "id": r.id,
        "subject_type": r.subject_type,
        "ip_masked": sec.mask_ip(r.ip) if r.ip else None,
        "token_prefix": (r.token[:8] if r.token else None),
        "username": r.username,
        "action": r.action,
        "scope": r.scope,
        "direction": r.direction,
        "delay_ms": r.delay_ms,
        "upload_kbps": r.upload_kbps,
        "download_kbps": r.download_kbps,
        "reason": r.reason,
        "auto": bool(r.auto),
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "expires_at": r.expires_at.isoformat() if r.expires_at else None,
        "recent_accounts": actors or [],
    }


def _actors_for(db: Session, ip: Optional[str]):
    if not ip:
        return []
    try:
        from redis import Redis
        r = Redis.from_url(settings.REDIS_URL)
        raw = {}
        for key in {ip, sec.normalize_ip(ip) or ip}:
            raw.update(r.hgetall(f"ipActors:{key}") or {})
        uids = []
        for k in raw.keys():
            key = k.decode() if isinstance(k, bytes) else k
            try:
                uids.append(int(key))
            except ValueError:
                pass
        if not uids:
            return []
        rows = db.execute(select(Account).where(Account.id.in_(uids))).scalars().all()
        return [a.name for a in rows]
    except Exception:
        return []


@router.get("/admin/list")
async def admin_list(request: Request, db: Session = Depends(get_db)):
    require_admin(request)
    rows = db.execute(select(IpControl).order_by(IpControl.id.desc())).scalars().all()
    now = datetime.utcnow()
    out = []
    for r in rows:
        if r.expires_at and r.expires_at <= now:
            continue
        out.append(_serialize(r, _actors_for(db, r.ip)))
    return {"rules": out, "top_scores": sec.get_ip_scores(10)}


@router.post("/admin")
async def admin_create(payload: ControlCreate, request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request)
    snapshot = security_policy.for_request(request)
    if payload.subject_type not in ("ip", "ip_token", "user"):
        raise HTTPException(status_code=400, detail="無效的主鍵類型")
    if payload.action not in ("slow", "block") or payload.scope not in ("transfer", "full", "stream"):
        raise HTTPException(status_code=400, detail="無效的動作/範圍")
    if payload.scope == "stream":
        payload.direction = "down"  # playback is downstream-only
    if payload.direction not in ("up", "down", "both"):
        raise HTTPException(status_code=400, detail="無效的方向")

    ip = user_id = username = token = None
    if payload.subject_type in ("ip", "ip_token"):
        ip = _canonical_rule_ip(payload.ip)
        if payload.subject_type == "ip_token":
            token = (payload.token or "").strip()
            if len(token) < 8:
                raise HTTPException(status_code=400, detail="需要提供分享連結 token")
    else:
        username = (payload.username or "").strip()
        account = db.execute(select(Account).where(Account.name == username)).scalars().first()
        if not account:
            raise HTTPException(status_code=404, detail="找不到該帳號")
        user_id = account.id

    # one row per (subject, scope): transfer / stream / full are independent knobs
    dup = db.execute(select(IpControl).where(
        IpControl.subject_type == payload.subject_type,
        IpControl.ip == ip, IpControl.token == token, IpControl.user_id == user_id,
        IpControl.scope == payload.scope,
    )).scalars().first()
    if dup:
        raise HTTPException(status_code=400, detail="此對象已有同範圍管控條目，請直接編輯")

    rule = IpControl(
        subject_type=payload.subject_type, ip=ip, token=token, user_id=user_id, username=username,
        action=payload.action, scope=payload.scope, direction=payload.direction,
        delay_ms=payload.delay_ms if payload.delay_ms is not None else snapshot.value("slow.upload_delay_ms"),
        upload_kbps=payload.upload_kbps if payload.upload_kbps is not None else (
            snapshot.value("slow.upload_kbps") if payload.direction in ("up", "both") else None),
        download_kbps=payload.download_kbps if payload.download_kbps is not None else (
            snapshot.value("slow.download_kbps") if payload.direction in ("down", "both") else None),
        reason=payload.reason, auto=False, created_by=admin.get("id"),
        expires_at=_parse_abs_expires(payload.expires_at) if payload.expires_at else (
            (datetime.utcnow() + timedelta(hours=payload.expires_in_hours)) if payload.expires_in_hours else None),
    )
    if rule.direction == "up":
        rule.download_kbps = None
    elif rule.direction == "down":
        rule.upload_kbps = None
    db.add(rule)
    db.commit()
    linked: list = []
    if payload.also_block_accounts and payload.subject_type == "ip":
        linked = _link_recent_accounts(db, rule, ip)
        db.commit()
    sec.invalidate_rules_cache()
    write_event("ipcontrol_create", ip, admin.get("username"), f"rule#{rule.id}",
                f"{payload.subject_type} action={payload.action} scope={payload.scope} dir={payload.direction} reason={payload.reason}"
                + (f" linked={','.join(linked)}" if linked else ""))
    return {"id": rule.id, "linked_accounts": linked}


@router.put("/admin/{rule_id:int}")
async def admin_update(rule_id: int, payload: ControlUpdate, request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request)
    rule = db.get(IpControl, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="管控條目不存在")
    if payload.action is not None:
        if payload.action not in ("slow", "block"):
            raise HTTPException(status_code=400, detail="無效的動作")
        rule.action = payload.action
    if payload.scope is not None:
        if payload.scope not in ("transfer", "full", "stream"):
            raise HTTPException(status_code=400, detail="無效的範圍")
        rule.scope = payload.scope
    if payload.direction is not None:
        if payload.direction not in ("up", "down", "both"):
            raise HTTPException(status_code=400, detail="無效的方向")
        rule.direction = payload.direction
    if payload.delay_ms is not None:
        rule.delay_ms = max(0, min(payload.delay_ms, 30000))
    if payload.upload_kbps is not None:
        rule.upload_kbps = max(16, min(payload.upload_kbps, 1_000_000))
    if payload.download_kbps is not None:
        rule.download_kbps = max(16, min(payload.download_kbps, 1_000_000))
    if payload.expires_at:
        rule.expires_at = _parse_abs_expires(payload.expires_at)
    elif payload.expires_in_hours != -1:
        rule.expires_at = (datetime.utcnow() + timedelta(hours=payload.expires_in_hours)) if payload.expires_in_hours else None
    if payload.reason is not None:
        rule.reason = payload.reason
    if rule.action == "block":
        rule.delay_ms = 0
    # bandwidth must follow the final direction (no stale values)
    if rule.direction == "up":
        rule.download_kbps = None
    elif rule.direction == "down":
        rule.upload_kbps = None
    rule.auto = False  # manual edit takes ownership of an auto rule
    db.commit()
    sec.invalidate_rules_cache()
    write_event("ipcontrol_update", rule.ip, admin.get("username"), f"rule#{rule.id}",
                f"action={rule.action} scope={rule.scope} dir={rule.direction}")
    return {"id": rule.id}


@router.delete("/admin/{rule_id}")
async def admin_delete(rule_id: int, request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request)
    rule = db.get(IpControl, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="管控條目不存在")
    db.delete(rule)
    db.commit()
    sec.invalidate_rules_cache()
    write_event("ipcontrol_delete", rule.ip, admin.get("username"), f"rule#{rule.id}", "解除管控")
    return {"deleted": rule_id}


class RecoverySubject(BaseModel):
    rule_id: Optional[StrictInt] = None
    subject_type: Literal["ip", "user", "ip_token"] = "ip"
    ip: Optional[str] = Field(None, max_length=45)
    username: Optional[str] = Field(None, max_length=128)
    token: Optional[str] = Field(None, max_length=100)


class RecoveryApply(BaseModel):
    subject: RecoverySubject
    rule_ids: list[StrictInt] = Field(default_factory=list, max_length=100)
    counters: list[str] = Field(default_factory=list, max_length=64)


def _recovery_state(db, target, snapshot):
    import ipaddress

    source = db.get(IpControl, target.rule_id) if target.rule_id is not None else None
    if target.rule_id is not None and source is None:
        raise HTTPException(404, "找不到選取的規則，請重新查詢")
    kind = source.subject_type if source else target.subject_type
    ip = uid = token = None
    warnings = []
    q = select(IpControl).where(IpControl.subject_type == kind)
    if kind == "user":
        account = db.get(Account, source.user_id) if source else db.scalar(
            select(Account).where(Account.name == (target.username or "").strip()))
        if account is None:
            raise HTTPException(404, "找不到帳號")
        uid, label = account.id, f"帳號：{account.name}"
        q = q.where(IpControl.user_id == uid)
    else:
        raw = source.ip if source else target.ip
        ip = _canonical_rule_ip(raw)
        net = ipaddress.ip_network(ip)
        bare = str(net.network_address) if net.num_addresses == 1 else None
        if not bare and not source:
            raise HTTPException(400, "查詢計數須指定單一 IP")
        q = q.where(IpControl.ip.in_({ip, bare} - {None}))
        label = f"IP：{sec.mask_ip(ip)}"
        if kind == "ip_token":
            token = source.token if source else (target.token or "").strip()
            if not token:
                raise HTTPException(400, "請指定完整分享連結識別碼")
            q = q.where(IpControl.token == token)
            label += "＋指定分享連結"
        else:
            label += "（此 IP 的共用計數）"
        ip = bare
        if not ip:
            warnings.append("網段規則可解除；歸零計數請另外指定單一 IP。")

    rules = db.scalars(q.where(IpControl.expires_at.is_(None) | (IpControl.expires_at > datetime.utcnow()))).all()
    if kind == "ip_token":
        rules = [rule for rule in rules if rule.token == token]
    specs = control_recovery.counters(kind, ip=ip, uid=uid, link=token, snapshot=snapshot) if ip or uid else []
    if kind == "ip_token" and specs:
        # Legacy download buckets share the first eight characters. Never clear
        # one for an unknown link or a prefix shared by multiple link records.
        found = [value for model in (File, Folder) for value in db.scalars(
            select(model.shared).where(model.shared.startswith(token[:8], autoescape=True)).limit(2))]
        if found != [token]:
            specs = [spec for spec in specs if spec.id != "share_download"]
            warnings.append("無法唯一辨認此分享下載計數，未提供歸零選項。")
    return label, rules, specs, warnings


@router.post("/admin/recovery/status")
def admin_recovery_status(target: RecoverySubject, request: Request, db: Session = Depends(get_db)):
    require_admin(request)
    label, rules, specs, warnings = _recovery_state(db, target, security_policy.for_request(request))
    try:
        records = control_recovery.inspect(sec._client(), specs) if specs else []
    except (RedisError, ValueError):
        records = []
        warnings.append("目前無法讀取計數，可單獨解除規則或稍後重試。")
    return {"label": label, "rules": [_serialize(rule) for rule in rules], "records": records, "warnings": warnings}


@router.post("/admin/recovery/apply")
def admin_recovery_apply(payload: RecoveryApply, request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request)
    if not payload.rule_ids and not payload.counters:
        raise HTTPException(400, "請選擇至少一項操作")
    label, rules, specs, _ = _recovery_state(db, payload.subject, security_policy.for_request(request))
    rule_ids = set(payload.rule_ids)
    selected = set(payload.counters)
    spec_by_id = {spec.id: spec for spec in specs}
    if not rule_ids <= {rule.id for rule in rules} or not selected <= spec_by_id.keys():
        raise HTTPException(409, "規則或計數範圍已變更，請重新查詢")

    # Start with counters while the selected rules are still in place; report
    # Redis and SQL separately because they do not share a transaction.
    failed = []
    cleared = []
    if selected:
        try:
            redis = sec._client()
            candidates = [spec_by_id[id_] for id_ in sorted(selected)]
            present = {row["id"] for row in control_recovery.inspect(redis, candidates)}
            if present:
                redis.delete(*(key for spec in candidates if spec.id in present for key in (spec.key, *spec.extra)))
            cleared = sorted(present)
            if selected - present:
                failed.append("部分選取的計數已到期或不存在。")
        except (RedisError, ValueError):
            failed.append("計數歸零無法確認，請重新查詢。")
    released = []
    if rule_ids:
        try:
            db.execute(delete(IpControl).where(IpControl.id.in_(rule_ids)))
            db.commit()
            sec.invalidate_rules_cache()
            released = sorted(rule_ids)
        except Exception:
            db.rollback()
            logger.exception("recovery rule deletion failed")
            failed.append("解除規則未完成，請重新查詢。")
    write_event("ipcontrol_recovery", request_client_ip(request), admin.get("username"), label,
                f"規則：{sorted(rule_ids)} → {released}；計數：{sorted(selected)} → {cleared}；{' '.join(failed)}")
    return {"released": released, "cleared": cleared, "failed": failed}


class SuspendRequest(BaseModel):
    username: str


@router.post("/admin/suspend")
async def admin_suspend_account(payload: SuspendRequest, request: Request, db: Session = Depends(get_db)):
    """小黑屋 + 踢出 session（IP 管控頁的帳號處置台階）."""
    admin = require_admin(request)
    account = db.execute(select(Account).where(Account.name == payload.username.strip())).scalars().first()
    if not account:
        raise HTTPException(status_code=404, detail="找不到該帳號")
    if account.identity == Identity.ADMIN:
        raise HTTPException(status_code=403, detail="不能停用其他管理員")
    account.enable = False
    db.commit()
    try:
        from redis import Redis
        r = Redis.from_url(settings.REDIS_URL)
        r.delete(f"session:{account.id}")
        r.delete(f"session_data:{account.id}")
    except Exception:
        pass
    try:
        from app.services import collab_events
        collab_events.revoke_user(account.id, "account suspended")
    except Exception:
        pass
    write_event("account_suspend", None, admin.get("username"), account.name, "由 IP Management 停用")
    return {"suspended": account.name}


@router.get("/admin/hotlinks")
async def admin_hotlinks(request: Request, ip: str = Query(..., max_length=45), db: Session = Depends(get_db)):
    """Recent share links an IP has been hammering (for one-click ip_token rule creation)."""
    require_admin(request)
    try:
        from redis import Redis
        r0 = Redis.from_url(settings.REDIS_URL)
        raw = r0.hgetall(f"hotlinks:{ip}") or r0.hgetall(f"hotlinks:{sec.normalize_ip(ip) or ip}")
    except Exception:
        raw = {}
    links = []
    for v in (raw or {}).values():
        token = v.decode() if isinstance(v, bytes) else str(v)
        f = db.execute(select(File).where(File.shared == token)).scalars().first()
        if f:
            owner = db.get(Account, f.owner_id)
            links.append({"token": token, "item": f.name, "type": "file", "owner": owner.name if owner else "?"})
            continue
        d = db.execute(select(Folder).where(Folder.shared == token)).scalars().first()
        if d:
            owner = db.get(Account, d.owner_id)
            links.append({"token": token, "item": d.name, "type": "folder", "owner": owner.name if owner else "?"})
    return {"links": links}


@router.get("/admin/ipactors")
async def admin_ip_actors(request: Request, db: Session = Depends(get_db),
                          ip: Optional[str] = Query(None, max_length=45),
                          rule_id: Optional[int] = Query(None)):
    """Accounts recently observed acting from an IP (with last activity).

    Correlation context ONLY: an entry here never proves who triggered a given
    rejection — that is the event's own verified actor, and shared egress IPs
    legitimately show several accounts. Accepts `rule_id` so the admin UI can
    ask per listed rule without ever receiving the unmasked address.
    """
    require_admin(request)
    raw = ip
    if rule_id is not None:
        rule = db.get(IpControl, rule_id)
        if rule is None:
            raise HTTPException(status_code=404, detail="找不到該規則")
        raw = rule.ip
    if not raw:
        raise HTTPException(status_code=400, detail="需要提供 ip 或 rule_id")
    return {"ip": sec.mask_ip(raw), "accounts": sec.recent_ip_actors(raw)}


# ---------------------------------------------------------------- risk thresholds
# "門檻" = how future requests will be judged (versioned, auditable,
# revertible). "規則" (endpoints above) = what is already in effect today.

class PolicyUpdate(BaseModel):
    changes: dict[str, StrictInt] = Field(max_length=64)
    reset_ids: list[str] = Field(default_factory=list, max_length=64)
    expected_version: int
    reason: Optional[str] = Field(None, max_length=200)


class PolicyReset(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=64)
    expected_version: int
    reason: Optional[str] = Field(None, max_length=200)


class PolicyRollback(BaseModel):
    to_version: int
    expected_version: int
    reason: Optional[str] = Field(None, max_length=200)


def _admin_stamp(request: Request) -> tuple[str, Optional[int]]:
    user = request.state.user
    return (str(user.get("username") or user.get("id") or "admin"), user.get("id"))


def _stale(exc: security_policy.StaleVersion) -> HTTPException:
    return HTTPException(status_code=409,
                         detail=f"設定已被其他頁面更新（目前 v{exc.current_version}），請重新載入後再改")


@router.get("/admin/policies")
async def admin_policies(request: Request):
    """Every registered threshold with its effective value and provenance."""
    require_admin(request)
    return security_policy.public_snapshot()


@router.get("/admin/policies/history")
async def admin_policy_history(request: Request, limit: int = Query(30, ge=1, le=200)):
    require_admin(request)
    return {"history": security_policy.history(limit)}


@router.put("/admin/policies")
async def admin_policy_update(payload: PolicyUpdate, request: Request):
    """Apply a validated group of edits as one new version (all or nothing)."""
    admin = require_admin(request)
    actor, actor_id = _admin_stamp(request)
    try:
        result = security_policy.commit(payload.changes, reset_ids=payload.reset_ids, actor=actor, actor_id=actor_id,
                                       reason=payload.reason,
                                       expected_version=payload.expected_version)
    except security_policy.StaleVersion as exc:
        raise _stale(exc)
    except security_policy.PolicyError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    write_event("policy_update", request_client_ip(request), admin.get("username"),
                f"v{result['version']}",
                f"{payload.reason or ''}｜" + "、".join(
                    f"{d['label']}:{d['before']}→{d['after']}" for d in result["changed"].values())
                or "無實際變更")
    sec.invalidate_rules_cache()
    return result


@router.post("/admin/policies/reset")
async def admin_policy_reset(payload: PolicyReset, request: Request):
    """Drop admin overrides -> deployment setting -> code default."""
    admin = require_admin(request)
    actor, actor_id = _admin_stamp(request)
    try:
        result = security_policy.reset_to_defaults(payload.ids, actor=actor, actor_id=actor_id,
                                                  reason=payload.reason,
                                                  expected_version=payload.expected_version)
    except security_policy.StaleVersion as exc:
        raise _stale(exc)
    except security_policy.PolicyError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    write_event("policy_reset", request_client_ip(request), admin.get("username"),
                f"v{result['version']}",
                f"恢復預設：{', '.join(result.get('reset') or []) or '-'}")
    sec.invalidate_rules_cache()
    return result


@router.get("/admin/policies/rollback-preview")
def admin_policy_rollback_preview(request: Request, to_version: int, expected_version: int):
    require_admin(request)
    try:
        return security_policy.preview_rollback(to_version, expected_version)
    except security_policy.StaleVersion as exc:
        raise _stale(exc)
    except security_policy.PolicyError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/admin/policies/rollback")
async def admin_policy_rollback(payload: PolicyRollback, request: Request):
    """Re-publish an older version as a NEW version (history stays append-only)."""
    admin = require_admin(request)
    actor, actor_id = _admin_stamp(request)
    try:
        result = security_policy.rollback_to(payload.to_version, actor=actor, actor_id=actor_id,
                                             reason=payload.reason,
                                             expected_version=payload.expected_version)
    except security_policy.StaleVersion as exc:
        raise _stale(exc)
    except security_policy.PolicyError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    write_event("policy_rollback", request_client_ip(request), admin.get("username"),
                f"v{result['version']}", f"回滾至 v{payload.to_version}")
    sec.invalidate_rules_cache()
    return result
