"""统一 Capability / Qualification 引擎（CWFLY-ADOPT-001 D 模块）。

设计：
- Capability：系统能力（后台/敏感操作），由旧的 rating/permissions 兼容映射而来；
- Qualification：业务资格（飞行/管制/席位/教员/考官），存 `growth_qualifications`，独立授予；
- 旧判定与服务端新判定对同一输入必须完全一致；`shadow` 模式强制走旧判定并记录差异，
  `new` 模式走新判定。切换前必须用 `run_shadow_report` 做全量 + 合成穷举，diff = 0。
- 新模块统一使用 `require_capability(...)` / `has_capability(...)` / `has_qualification(...)`。
"""
from __future__ import annotations

import datetime as dt
import itertools
import logging
from typing import Any, Iterable, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.utils.security import ALL_PERMISSIONS, string_to_perms

log = logging.getLogger("cwfly.access_engine")

# 仅作为兼容来源的 rating 阈值；不再让业务代码散落判断。
RATING_THRESHOLDS: tuple[int, ...] = (8, 9, 10, 11, 12)

CAPABILITY_CATALOG: dict[str, dict[str, Any]] = {
    "admin.access": {
        "label": "访问管理后台",
        "category": "基础",
        "description": "rating >= 8 且至少有一个细分权限（沿用旧 require_admin_access 语义）",
        "permissions": [],
        "min_rating": None,
    },
    "user.manage": {"label": "用户管理", "category": "后台", "description": "管理用户资料、等级与权限", "permissions": ["user"], "min_rating": None},
    "flightplan.review": {"label": "飞行计划管理", "category": "后台", "description": "管理与审核用户飞行计划", "permissions": ["flightplan"], "min_rating": None},
    "event.manage": {"label": "活动运营", "category": "活动", "description": "模板、活动配置、状态与席位", "permissions": ["event"], "min_rating": None},
    "event.settle": {"label": "活动结算与申诉", "category": "活动", "description": "自动到场结算、积分发放、申诉处理", "permissions": ["event"], "min_rating": None},
    "sessions.manage": {"label": "会话与时长管理", "category": "活动", "description": "会话异常复核、重算与同步", "permissions": ["event", "online"], "min_rating": None},
    "controller.manage": {"label": "管制管理", "category": "后台", "description": "管制员与席位管理", "permissions": ["controller"], "min_rating": None},
    "staff.manage": {"label": "职员管理", "category": "后台", "description": "职员申请与公告管理", "permissions": ["staff"], "min_rating": None},
    "ticket.manage": {"label": "工单管理", "category": "后台", "description": "工单处理", "permissions": ["ticket"], "min_rating": None},
    "online.manage": {"label": "在线与日志管理", "category": "后台", "description": "在线客户端、登录日志与审计日志", "permissions": ["online"], "min_rating": None},
    "onboarding.manage": {"label": "首连规则题库管理", "category": "首连", "description": "题库版本、豁免与首连数据", "permissions": ["staff"], "min_rating": None},
    "training.review": {"label": "培训内容审核", "category": "培训", "description": "既有培训课程与考试审核", "permissions": ["staff", "controller"], "min_rating": None},
    "atc.academy.manage": {"label": "ATC 学院管理", "category": "ATC", "description": "学院配置、题库、面试/预约/实习管理", "permissions": ["controller", "staff"], "min_rating": None},
    "atc.release": {"label": "ATC 资格放行", "category": "ATC", "description": "高风险管理动作（评级 >= 11）", "permissions": [], "min_rating": 11},
    "points.adjust": {"label": "积分调整", "category": "积分", "description": "调整用户既有积分账本", "permissions": ["user"], "min_rating": None},
    "docs.publish": {"label": "制度与公告发布", "category": "信任", "description": "发布版本化制度、变更日志与系统状态", "permissions": ["staff"], "min_rating": None},
    "releases.publish": {"label": "客户端版本发布", "category": "生态", "description": "管理客户端 release 元数据与发布状态", "permissions": ["user"], "min_rating": None},
    "access.admin": {"label": "资格与访问管理", "category": "权限", "description": "查看 shadow 报告、授予/撤销业务资格", "permissions": ["user"], "min_rating": None},
    "governance.review": {"label": "敏感操作复核", "category": "治理", "description": "双人复核中的审批人", "permissions": [], "min_rating": 11},
}

QUALIFICATION_CATALOG: dict[str, dict[str, Any]] = {
    "pilot.basic": {"label": "基础飞行员", "category": "飞行"},
    "atc.trainee": {"label": "ATC 学员", "category": "ATC"},
    "atc.seat.GND": {"label": "地面席位资格", "category": "ATC 席位"},
    "atc.seat.DEL": {"label": "放行席位资格", "category": "ATC 席位"},
    "atc.seat.TWR": {"label": "塔台席位资格", "category": "ATC 席位"},
    "atc.seat.APP": {"label": "进近席位资格", "category": "ATC 席位"},
    "atc.seat.CTR": {"label": "区域席位资格", "category": "ATC 席位"},
    "atc.instructor": {"label": "教员", "category": "ATC 教员"},
    "atc.mentor": {"label": "带教", "category": "ATC 教员"},
    "atc.examiner": {"label": "考官", "category": "ATC 教员"},
    "event.controller": {"label": "活动管制员", "category": "活动"},
}

_BUSINESS_CAPABILITIES = tuple(k for k in CAPABILITY_CATALOG if k != "admin.access")


def get_mode() -> str:
    """当前权限引擎模式：shadow（强制旧判定）或 new（新判定）；非法值回退 shadow。"""
    value = str(getattr(settings, "ACCESS_ENGINE_MODE", "shadow") or "shadow").strip().lower()
    return value if value in ("shadow", "new") else "shadow"


def _snapshot_dict(user: Any) -> dict[str, Any]:
    if isinstance(user, dict):
        return user
    return {
        "cid": getattr(user, "cid", ""),
        "username": getattr(user, "username", ""),
        "rating": getattr(user, "rating", 0),
        "permissions": getattr(user, "permissions", ""),
        "fsdLevel": getattr(user, "fsdLevel", 0),
    }


def _rating(snapshot: dict[str, Any]) -> int:
    try:
        return int(snapshot.get("rating") or 0)
    except (TypeError, ValueError):
        return 0


def _perms(snapshot: dict[str, Any]) -> list[str]:
    return string_to_perms(snapshot.get("permissions") or "")


# ---------------------------------------------------------------------------
# 旧判定（与 app/utils/security.py、app/deps.py 逐字等价）
# ---------------------------------------------------------------------------
def legacy_decide(snapshot: Any, guard: dict[str, Any]) -> bool:
    user = _snapshot_dict(snapshot)
    kind = str(guard.get("kind") or "")
    rating = _rating(user)
    perms = set(_perms(user))
    if kind == "rating":
        return rating >= int(guard.get("min") or 0)
    if kind == "permission":
        allowed = rating >= 11 or str(guard.get("perm") or "") in perms
        if guard.get("min") is not None:
            allowed = allowed and rating >= int(guard["min"])
        return allowed
    if kind == "admin_access":
        # 注意：旧 has_any_permission 不会因 rating>=11 自动为真，必须保持该细节。
        return rating >= 8 and len(perms) > 0
    raise ValueError(f"unknown guard kind: {kind!r}")


# ---------------------------------------------------------------------------
# 新判定：capabilities_for 是唯一事实来源
# ---------------------------------------------------------------------------
def capabilities_for(user: Any) -> set[str]:
    """返回内部 capability 集合（含 rank.* / legacy.perm.* / 业务 capability）。"""
    snapshot = _snapshot_dict(user)
    rating = _rating(snapshot)
    perms = set(_perms(snapshot))
    caps: set[str] = set()

    for n in RATING_THRESHOLDS:
        if rating >= n:
            caps.add(f"rank.at_least.{n}")
    if rating >= 11:
        for perm in ALL_PERMISSIONS:
            caps.add(f"legacy.perm.{perm}")
        caps.update(_BUSINESS_CAPABILITIES)
    else:
        for perm in perms:
            if perm in ALL_PERMISSIONS:
                caps.add(f"legacy.perm.{perm}")
        for cap in _BUSINESS_CAPABILITIES:
            rule = CAPABILITY_CATALOG[cap]
            required = set(rule.get("permissions") or [])
            if required & perms:
                caps.add(cap)
            elif rule.get("min_rating") is not None and rating >= int(rule["min_rating"]):
                caps.add(cap)
    # rating>=11 且 min_rating 规则（例如 atc.release）
    for cap in _BUSINESS_CAPABILITIES:
        rule = CAPABILITY_CATALOG[cap]
        if rule.get("min_rating") is not None and rating >= int(rule["min_rating"]):
            caps.add(cap)
    if rating >= 8 and perms:
        caps.add("admin.access")
    return caps


def public_capabilities(user: Any) -> list[str]:
    caps = capabilities_for(user)
    return sorted(c for c in caps if c in CAPABILITY_CATALOG)


def capability_details(user: Any) -> list[dict[str, Any]]:
    caps = set(public_capabilities(user))
    return [
        {
            "key": key,
            "label": CAPABILITY_CATALOG[key]["label"],
            "category": CAPABILITY_CATALOG[key]["category"],
            "description": CAPABILITY_CATALOG[key]["description"],
        }
        for key in sorted(caps)
    ]


def has_capability(user: Any, capability: str) -> bool:
    snapshot = _snapshot_dict(user)
    cap = str(capability or "")
    if cap == "admin.access":
        return legacy_decide(snapshot, {"kind": "admin_access"})
    return cap in capabilities_for(snapshot)


def capability_decide(user: Any, guard: dict[str, Any]) -> bool:
    snapshot = _snapshot_dict(user)
    caps = capabilities_for(snapshot)
    rating = _rating(snapshot)
    kind = str(guard.get("kind") or "")
    if kind == "rating":
        return f"rank.at_least.{int(guard.get('min') or 0)}" in caps
    if kind == "permission":
        perm = str(guard.get("perm") or "")
        allowed = (rating >= 11 and perm not in ALL_PERMISSIONS) or f"legacy.perm.{perm}" in caps
        if guard.get("min") is not None:
            allowed = allowed and f"rank.at_least.{int(guard['min'])}" in caps
        return allowed
    if kind == "admin_access":
        return "admin.access" in caps
    raise ValueError(f"unknown guard kind: {kind!r}")


_RECENT_MISMATCHES: list[dict[str, Any]] = []
_MISMATCH_COUNT = 0
_MAX_MISMATCH_RECORDS = 50


def _record_mismatch(snapshot: dict[str, Any], guard: dict[str, Any], legacy: bool, new: bool) -> None:
    global _MISMATCH_COUNT
    _MISMATCH_COUNT += 1
    if len(_RECENT_MISMATCHES) < _MAX_MISMATCH_RECORDS:
        rec = {
            "cid": str(snapshot.get("cid") or ""),
            "rating": _rating(snapshot),
            "permissions": str(snapshot.get("permissions") or ""),
            "guard": _guard_key(guard),
            "legacy": legacy,
            "new": new,
            "at": dt.datetime.now(dt.timezone.utc).isoformat(),
        }
        _RECENT_MISMATCHES.append(rec)
        log.error("[access-shadow] capability mismatch %s", rec)


def recent_shadow_mismatches() -> list[dict[str, Any]]:
    return list(_RECENT_MISMATCHES)


def decide_guard(user: Any, guard: dict[str, Any]) -> bool:
    """运行时统一判定入口：shadow 强制旧行为，new 走新行为；持续对比并记录差异。"""
    snapshot = _snapshot_dict(user)
    legacy = legacy_decide(snapshot, guard)
    new = capability_decide(snapshot, guard)
    if legacy != new:
        _record_mismatch(snapshot, guard, legacy, new)
    return new if get_mode() == "new" else legacy


# ---------------------------------------------------------------------------
# Guard 目录与 shadow 报告
# ---------------------------------------------------------------------------
def guard_catalog() -> list[dict[str, Any]]:
    guards: list[dict[str, Any]] = []
    for n in (8, 9, 11, 12):
        guards.append({"kind": "rating", "min": n})
    for perm in ALL_PERMISSIONS:
        guards.append({"kind": "permission", "perm": perm})
    for perm in ALL_PERMISSIONS:
        for n in (11, 12):
            guards.append({"kind": "permission", "perm": perm, "min": n})
    guards.append({"kind": "admin_access"})
    return guards


def _guard_key(guard: dict[str, Any]) -> str:
    kind = str(guard.get("kind") or "")
    if kind == "rating":
        return f"rating>={int(guard.get('min') or 0)}"
    if kind == "permission":
        base = f"perm:{guard.get('perm')}"
        if guard.get("min") is not None:
            base += f"&rating>={int(guard['min'])}"
        return base
    return kind


def _normalize_user(row: Any) -> dict[str, Any]:
    m = row._mapping if hasattr(row, "_mapping") else row
    return {
        "cid": str(m.get("cid") or ""),
        "username": str(m.get("username") or ""),
        "rating": int(m.get("rating") or 0),
        "permissions": str(m.get("permissions") or ""),
    }


def _normalize_snapshot(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "cid": str(user.get("cid") or ""),
        "rating": int(user.get("rating") or 0),
        "permissions": str(user.get("permissions") or ""),
    }


def _synthetic_snapshots() -> Iterable[dict[str, Any]]:
    """评级 0..12 × 7 个旧权限的全部 128 个子集（穷举，不依赖生产数据）。"""
    for rating in range(0, 13):
        for mask in range(0, 1 << len(ALL_PERMISSIONS)):
            chosen = [ALL_PERMISSIONS[i] for i in range(len(ALL_PERMISSIONS)) if mask & (1 << i)]
            yield {"cid": f"synthetic:{rating}:{mask}", "rating": rating, "permissions": ",".join(chosen)}


def run_shadow_report(users: Iterable[Any] | None = None, *, include_synthetic: bool = True) -> dict[str, Any]:
    """对实际用户 + 合成穷举做旧/新判定对比，返回可序列化的报告。"""
    guards = guard_catalog()
    normalized = [_normalize_user(u) for u in (users or [])]
    diffs: list[dict[str, Any]] = []
    per_user: list[dict[str, Any]] = []
    total_checks = 0
    legacy_allowed = 0
    for u in normalized:
        check_count = 0
        allowed_count = 0
        for g in guards:
            legacy = legacy_decide(u, g)
            new = capability_decide(u, g)
            total_checks += 1
            check_count += 1
            if legacy:
                allowed_count += 1
                legacy_allowed += 1
            if legacy != new and len(diffs) < 100:
                diffs.append({"cid": u["cid"], "rating": u["rating"], "permissions": u["permissions"], "guard": _guard_key(g), "legacy": legacy, "new": new})
        per_user.append({
            "cid": u["cid"],
            "rating": u["rating"],
            "permissions": ",".join(_perms(u)),
            "checks": check_count,
            "legacyAllowed": allowed_count,
            "diff": 0,
        })
    # per_user diff 统计（超出 100 条时仍准确）
    diff_by_cid: dict[str, int] = {}
    for u in normalized:
        n = sum(1 for g in guards if legacy_decide(u, g) != capability_decide(u, g))
        diff_by_cid[u["cid"]] = n
    for row in per_user:
        row["diff"] = diff_by_cid.get(row["cid"], 0)

    synthetic_snapshots = 0
    synthetic_checks = 0
    if include_synthetic:
        for u in _synthetic_snapshots():
            synthetic_snapshots += 1
            for g in guards:
                legacy = legacy_decide(u, g)
                new = capability_decide(u, g)
                synthetic_checks += 1
                if legacy != new and len(diffs) < 100:
                    diffs.append({
                        "cid": u["cid"], "rating": u["rating"], "permissions": u["permissions"],
                        "guard": _guard_key(g), "legacy": legacy, "new": new,
                    })
                if legacy != new:
                    total_checks += 1
                else:
                    total_checks += 1

    diff_count = sum(diff_by_cid.values()) + sum(
        1
        for u in (_synthetic_snapshots() if include_synthetic else [])
        for g in guards
        if legacy_decide(u, g) != capability_decide(u, g)
    )
    profiles: dict[tuple[int, str], int] = {}
    for u in normalized:
        key = (u["rating"], ",".join(_perms(u)))
        profiles[key] = profiles.get(key, 0) + 1
    report = {
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "mode": get_mode(),
        "guards": [_guard_key(g) for g in guards],
        "guardCount": len(guards),
        "usersTested": len(normalized),
        "syntheticSnapshots": synthetic_snapshots,
        "totalChecks": total_checks,
        "legacyAllowed": legacy_allowed,
        "diffCount": diff_count,
        "zeroDiff": diff_count == 0,
        "diffs": diffs,
        "userProfiles": [
            {"rating": rating, "permissions": perms, "users": count}
            for (rating, perms), count in sorted(profiles.items())
        ],
        "perUser": per_user,
        "notes": [
            "guards 覆盖 rating 阈值 8/9/11/12、7 个旧权限、权限+rating(11/12) 组合以及 admin_access。",
            "synthetic 穷举 rating 0..12 × 7 个旧权限的 128 个子集。",
            "判定等价不依赖生产用户碰巧符合；切换前仍需对当前生产用户重跑。",
        ],
    }
    return report


# ---------------------------------------------------------------------------
# 数据表：qualifications / shadow runs
# ---------------------------------------------------------------------------
async def ensure_schema(db: Optional[AsyncSession] = None) -> None:
    own = db is None
    if own:
        from app.db.session import SessionLocal

        db = SessionLocal()
    try:
        await db.execute(text(
            "CREATE TABLE IF NOT EXISTS `growth_qualifications` ("
            "`id` BIGINT NOT NULL AUTO_INCREMENT,"
            "`cid` VARCHAR(24) NOT NULL,"
            "`qualification` VARCHAR(64) NOT NULL,"
            "`scope` VARCHAR(64) NOT NULL DEFAULT '',"
            "`status` VARCHAR(16) NOT NULL DEFAULT 'active',"
            "`evidence` VARCHAR(512) NOT NULL DEFAULT '',"
            "`grantedBy` VARCHAR(24) NOT NULL DEFAULT '',"
            "`effectiveAt` DATETIME(3) NOT NULL,"
            "`expiresAt` DATETIME(3) NULL,"
            "`recencyAt` DATETIME(3) NULL,"
            "`createdAt` DATETIME(3) NOT NULL,"
            "`updatedAt` DATETIME(3) NOT NULL,"
            "PRIMARY KEY (`id`),"
            "UNIQUE KEY `uq_growth_qualifications` (`cid`,`qualification`,`scope`),"
            "KEY `idx_growth_qual_cid` (`cid`,`status`),"
            "KEY `idx_growth_qual_name` (`qualification`,`status`)"
            ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        ))
        await db.execute(text(
            "CREATE TABLE IF NOT EXISTS `growth_access_shadow_runs` ("
            "`id` BIGINT NOT NULL AUTO_INCREMENT,"
            "`runBy` VARCHAR(24) NOT NULL DEFAULT '',"
            "`mode` VARCHAR(16) NOT NULL DEFAULT 'shadow',"
            "`totalUsers` INT NOT NULL DEFAULT 0,"
            "`totalChecks` INT NOT NULL DEFAULT 0,"
            "`syntheticChecks` INT NOT NULL DEFAULT 0,"
            "`diffCount` INT NOT NULL DEFAULT 0,"
            "`zeroDiff` TINYINT(1) NOT NULL DEFAULT 0,"
            "`resultJson` LONGTEXT NOT NULL,"
            "`createdAt` DATETIME(3) NOT NULL,"
            "PRIMARY KEY (`id`),"
            "KEY `idx_growth_shadow_created` (`createdAt`)"
            ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        ))
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    finally:
        if own:
            await db.close()


def _iso(value: Any) -> Any:
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    return value


def _qual_row(row: Any) -> dict[str, Any]:
    m = row._mapping if hasattr(row, "_mapping") else row
    return {k: _iso(m.get(k)) for k in (
        "id", "cid", "qualification", "scope", "status", "evidence", "grantedBy",
        "effectiveAt", "expiresAt", "recencyAt", "createdAt", "updatedAt",
    ) if k in m}


async def get_qualifications(db: AsyncSession, cid: str, active_only: bool = True) -> list[dict[str, Any]]:
    sql = (
        "SELECT id, cid, qualification, scope, status, evidence, `grantedBy`, `effectiveAt`, `expiresAt`, "
        "`recencyAt`, `createdAt`, `updatedAt` FROM `growth_qualifications` WHERE cid=:cid"
    )
    if active_only:
        sql += " AND status='active' AND (`expiresAt` IS NULL OR `expiresAt` > NOW(3))"
    sql += " ORDER BY `qualification`, `scope`"
    try:
        rows = (await db.execute(text(sql), {"cid": str(cid)})).all()
    except Exception:
        return []
    return [_qual_row(r) for r in rows]


async def has_qualification(db: AsyncSession, cid: str, qualification: str | Iterable[str], scope: Optional[str] = None) -> bool:
    names = [qualification] if isinstance(qualification, str) else list(qualification)
    names = [str(n) for n in names if n]
    if not names:
        return False
    rows = await get_qualifications(db, cid, active_only=True)
    for row in rows:
        if row.get("qualification") in names and (scope is None or str(row.get("scope") or "") == str(scope)):
            return True
    return False


def _parse_dt(value: Any) -> Optional[dt.datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    raw = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = dt.datetime.fromisoformat(raw)
        if parsed.tzinfo:
            parsed = parsed.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError:
        return None


async def grant_qualification(
    db: AsyncSession,
    cid: str,
    qualification: str,
    scope: str = "",
    evidence: str = "",
    granted_by: str = "",
    expires_at: Any = None,
) -> dict[str, Any]:
    """授予/续期业务资格（幂等 upsert）。校验 qualification 必须在目录内。"""
    await ensure_schema(db)
    cid = str(cid or "").strip()[:24]
    qualification = str(qualification or "").strip()
    if not cid:
        raise ValueError("缺少 CID")
    if qualification not in QUALIFICATION_CATALOG:
        raise ValueError("未知资格类型")
    scope = str(scope or "").strip()[:64]
    expires = _parse_dt(expires_at)
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    await db.execute(
        text(
            "INSERT INTO `growth_qualifications` "
            "(cid, qualification, scope, status, evidence, `grantedBy`, `effectiveAt`, `expiresAt`, `createdAt`, `updatedAt`) "
            "VALUES (:cid, :q, :scope, 'active', :evidence, :by, :now, :exp, :now, :now) "
            "ON DUPLICATE KEY UPDATE status='active', evidence=VALUES(evidence), `grantedBy`=VALUES(`grantedBy`), "
            "`effectiveAt`=VALUES(`effectiveAt`), `expiresAt`=VALUES(`expiresAt`), `updatedAt`=VALUES(`updatedAt`)"
        ),
        {"cid": cid, "q": qualification, "scope": scope, "evidence": str(evidence or "")[:512], "by": str(granted_by or "")[:24], "now": now, "exp": expires},
    )
    await db.commit()
    rows = await get_qualifications(db, cid, active_only=False)
    match = next((r for r in rows if r.get("qualification") == qualification and (r.get("scope") or "") == scope), None)
    return match or {"cid": cid, "qualification": qualification, "scope": scope, "status": "active", "expiresAt": _iso(expires)}


async def revoke_qualification(
    db: AsyncSession,
    cid: str,
    qualification: str,
    scope: Optional[str] = None,
    reason: str = "",
) -> dict[str, Any]:
    """撤销业务资格（按 qualification，可选 scope）；返回撤销行数。"""
    await ensure_schema(db)
    sql = "UPDATE `growth_qualifications` SET status='revoked', evidence=:evidence, `updatedAt`=:now WHERE cid=:cid AND qualification=:q AND status='active'"
    params: dict[str, Any] = {
        "cid": str(cid or "").strip()[:24],
        "q": str(qualification or "").strip(),
        "evidence": str(reason or "revoked")[:512],
        "now": dt.datetime.now(dt.timezone.utc).replace(tzinfo=None),
    }
    if scope is not None:
        sql += " AND scope=:scope"
        params["scope"] = str(scope)
    result = await db.execute(text(sql), params)
    await db.commit()
    return {"revoked": int(result.rowcount or 0), "cid": params["cid"], "qualification": params["q"]}


async def list_qualifications_admin(db: AsyncSession, cid: str = "", limit: int = 200) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 200), 500))
    sql = (
        "SELECT q.id, q.cid, q.qualification, q.scope, q.status, q.evidence, q.`grantedBy`, "
        "q.`effectiveAt`, q.`expiresAt`, q.`recencyAt`, q.`createdAt`, q.`updatedAt`, u.username "
        "FROM `growth_qualifications` q LEFT JOIN `User` u ON u.cid = q.cid WHERE 1=1"
    )
    params: dict[str, Any] = {}
    if cid:
        sql += " AND q.cid=:cid"
        params["cid"] = str(cid)
    sql += " ORDER BY q.`updatedAt` DESC LIMIT :lim"
    params["lim"] = limit
    try:
        rows = (await db.execute(text(sql), params)).all()
    except Exception:
        return []
    out = []
    for row in rows:
        item = _qual_row(row)
        item["username"] = str(row._mapping.get("username") or "")
        out.append(item)
    return out


# ---------------------------------------------------------------------------
# FastAPI 依赖工厂（延迟导入 deps，避免循环依赖）
# ---------------------------------------------------------------------------
def require_capability(capability: str):
    from fastapi import Depends

    from app.deps import AuthFailure, get_verified_user

    async def _dep(user=Depends(get_verified_user)):
        if not has_capability(user, capability):
            raise AuthFailure(403, f"权限不足：缺少能力「{capability}」")
        return user

    return _dep


def require_qualification(qualification: str | Iterable[str], scope: Optional[str] = None):
    from fastapi import Depends

    from app.db.session import get_db
    from app.deps import AuthFailure, get_verified_user

    async def _dep(user=Depends(get_verified_user), db: AsyncSession = Depends(get_db)):
        if not await has_qualification(db, user.cid, qualification, scope=scope):
            label = qualification if isinstance(qualification, str) else "/".join(qualification)
            raise AuthFailure(403, f"缺少业务资格：{label}")
        return user

    return _dep


# ---------------------------------------------------------------------------
# 聚合 ensure（main.py 只调这一个入口）
# ---------------------------------------------------------------------------
async def ensure_adoption_schemas() -> dict[str, str]:
    """幂等初始化所有增强模块的表；单模块失败只记录，不阻塞主服务启动。"""
    results: dict[str, str] = {}
    modules = (
        ("access_engine", "ensure_schema"),
        ("onboarding_service", "ensure_schema"),
        ("trust_service", "ensure_schema"),
        ("flight_sessions", "ensure_schema"),
        ("event_ops_service", "ensure_schema"),
        ("academy_service", "ensure_schema"),
        ("open_service", "ensure_schema"),
        ("governance_service", "ensure_schema"),
    )
    import importlib

    for name, func in modules:
        try:
            mod = importlib.import_module(f"app.services.{name}")
            fn = getattr(mod, func, None)
            if fn is None:
                results[name] = "missing-ensure"
                continue
            result = fn()
            if hasattr(result, "__await__"):
                await result
            results[name] = "ok"
        except Exception as exc:  # noqa: BLE001
            results[name] = f"error: {type(exc).__name__}: {str(exc)[:200]}"
            log.warning("[adoption] ensure_schema %s failed: %s", name, exc)
    return results


async def record_shadow_run(db: AsyncSession, run_by: str, report: dict[str, Any]) -> int:
    import json

    await ensure_schema(db)
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    result = await db.execute(
        text(
            "INSERT INTO `growth_access_shadow_runs` "
            "(`runBy`, mode, `totalUsers`, `totalChecks`, `syntheticChecks`, `diffCount`, `zeroDiff`, `resultJson`, `createdAt`) "
            "VALUES (:by, :mode, :users, :checks, :syn, :diff, :zero, :json, :now)"
        ),
        {
            "by": str(run_by or "")[:24], "mode": str(report.get("mode") or "shadow"),
            "users": int(report.get("usersTested") or 0), "checks": int(report.get("totalChecks") or 0),
            "syn": int(report.get("syntheticSnapshots") or 0), "diff": int(report.get("diffCount") or 0),
            "zero": 1 if report.get("zeroDiff") else 0, "json": json.dumps(report, ensure_ascii=False),
            "now": now,
        },
    )
    await db.commit()
    return int(result.lastrowid or 0)


async def latest_shadow_run(db: AsyncSession) -> Optional[dict[str, Any]]:
    import json

    try:
        row = (
            await db.execute(text(
                "SELECT id, `runBy`, mode, `totalUsers`, `totalChecks`, `syntheticChecks`, `diffCount`, `zeroDiff`, `resultJson`, `createdAt` "
                "FROM `growth_access_shadow_runs` ORDER BY id DESC LIMIT 1"
            ))
        ).first()
    except Exception:
        return None
    if not row:
        return None
    m = row._mapping
    try:
        report = json.loads(m.get("resultJson") or "{}")
    except Exception:
        report = {}
    return {
        "id": m.get("id"), "runBy": m.get("runBy"), "mode": m.get("mode"),
        "totalUsers": m.get("totalUsers"), "totalChecks": m.get("totalChecks"),
        "syntheticChecks": m.get("syntheticChecks"), "diffCount": m.get("diffCount"),
        "zeroDiff": bool(m.get("zeroDiff")), "createdAt": _iso(m.get("createdAt")),
        "report": report,
    }


__all__ = [
    "CAPABILITY_CATALOG", "QUALIFICATION_CATALOG", "RATING_THRESHOLDS",
    "legacy_decide", "capability_decide", "capabilities_for", "public_capabilities",
    "capability_details", "has_capability", "decide_guard", "guard_catalog",
    "run_shadow_report", "ensure_schema", "ensure_adoption_schemas",
    "get_qualifications", "has_qualification", "grant_qualification", "revoke_qualification",
    "list_qualifications_admin", "require_capability", "require_qualification",
    "record_shadow_run", "latest_shadow_run", "recent_shadow_mismatches", "get_mode",
]
