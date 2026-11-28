"""Inspect/reset only known counters for an explicitly resolved subject."""
from dataclasses import dataclass

from app.services import security_policy as policy


@dataclass(frozen=True)
class Counter:
    id: str
    label: str
    key: str
    extra: tuple[str, ...] = ()
    limit: int | None = None


def counters(kind, *, ip=None, uid=None, link=None, snapshot):
    def renewable(id_, label, key, limit=None, transfer=False):
        extras = (f"{key}:w",)
        if transfer:
            extras += (f"{key}:s1", f"{key}:s2")
        return Counter(id_, label, key, extras, limit)

    if kind == "user":
        return [renewable("upload", "帳號上傳量", f"xfer:up:u{uid}", transfer=True),
                renewable("download", "帳號下載量", f"xfer:dn:u{uid}", transfer=True)]
    if kind == "ip_token":
        return [renewable("share_download", "指定分享連結下載量", f"xfer:dn:a{ip}:{link[:8]}", transfer=True),
                Counter("share_password", "指定分享連結密碼錯誤次數", f"sharePwFail:{link}:{ip}",
                        limit=snapshot.value("share.password_failures_per_window"))]

    flood = renewable("flood", "全站請求量", f"glb:{ip}", snapshot.value("global.flood_requests_per_ip"))
    rows = [Counter(flood.id, flood.label, flood.key, (*flood.extra, f"secLogged:flood:{ip}:-"), flood.limit),
            Counter("score", "一般違規積分", f"secScore:{ip}"),
            Counter("auth_score", "驗證類違規積分", f"secScoreA:{ip}"),
            Counter("ladder", "封鎖階梯（累計次數）", f"secStrikes:{ip}"),
            Counter("stage", "自動處置狀態", f"secStage:{ip}")]
    by_path = {}
    for item in policy.POLICIES:
        if item.id.startswith("endpoint.") and item.route:
            by_path.setdefault(item.route, []).append(item)
    for path, items in by_path.items():
        key = f"rate_limit:{ip}:{path}"
        rows.append(Counter(items[0].id, "／".join(p.label for p in items), key, (f"{key}:strike",),
                            min(snapshot.value(p.id) for p in items)))
    return rows


def inspect(redis, specs):
    pipe = redis.pipeline(transaction=True)
    for spec in specs:
        pipe.get(spec.key)
        pipe.pttl(spec.key)
        if spec.extra:
            pipe.exists(*spec.extra)
    values = iter(pipe.execute())
    records = []
    for spec in specs:
        value, ttl = int(next(values) or 0), next(values)
        has_extra = bool(next(values)) if spec.extra else False
        if value <= 0 and not has_extra:
            continue
        records.append({"id": spec.id, "label": spec.label, "count": value,
                        "remaining_seconds": (ttl + 999) // 1000 if ttl >= 0 else None,
                        "at_limit": spec.limit is not None and value >= spec.limit})
    return records
