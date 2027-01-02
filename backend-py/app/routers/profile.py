"""/api/profile 路由（逐接口对齐 Node src/routes/profile.js）。

端点：
- GET    /             个人信息
- PUT    /             修改密码（必须校验原密码）
- POST   /avatar       上传头像（5MB，png/jpg/jpeg/webp/gif）
- PUT    /info         更新 qq / avatar（邮箱改动走验证流程）
- POST   /bg-image     上传背景图（10MB，每日 5 次）
- DELETE /bg-image     恢复默认背景
- POST   /send-verify  发送邮箱验证码
- POST   /verify-email 校验邮箱验证码并绑定
"""
from __future__ import annotations

import datetime as dt
import hashlib
import logging
import re
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.session import get_db
from app.deps import CurrentUser, get_current_user, get_verified_user
from app.middleware.rate_limit import Limit, rate_limiter
from app.services import mailer, rate_limit_store
from app.services import profile_store as ps
from app.services.qq_binding import mask_qq
from app.services import profile_uploads as pu
from app.services import token_state
from app.services import two_factor as twofa
from app.services.token import sign_token
from app.services.zh_time_service import zh_locale
from app.utils.json_compat import JSJSONResponse
from app.utils.security import hash_password, sha256_hex, validate_password, verify_password
from app.utils.session_cookie import set_auth_cookies

log = logging.getLogger("cwfly.profile")
router = APIRouter(prefix="/profile", tags=["profile"])

# 安全（F-07）：个人中心邮箱验证码的 IP 级限流（共享存储，多 worker 一致）。
# 目标邮箱 60s 冷却 + 账号级 5 次/10 分钟尝试上限在 handler 内用 rate_limit_store 实现。
_profile_send_limit = Limit("profile-send-verify", 15 * 60, 5, "验证码请求过于频繁，请稍后再试")
profile_send_limiter = rate_limiter(_profile_send_limit)
_profile_verify_limit = Limit("profile-verify-email", 15 * 60, 10, "请求过于频繁，请稍后再试")
profile_verify_limiter = rate_limiter(_profile_verify_limit)

MESSAGE_OPERATION_FAILED = "操作失败"
# 背景图不再暴露可枚举的 /uploads 文件名；统一走鉴权读取接口
BG_PUBLIC_URL = "/api/profile/bg-image"

# 安全（P2-9）：头像只允许站内上传目录前缀（或服务端生成的 QQ 头像），
# 防止把任意 URL 写进数据库后被前端当链接/HTML 渲染。
ALLOWED_AVATAR_PREFIXES = ("/uploads/avatars/",)
ALLOWED_AVATAR_HOSTS = ("q1.qlogo.cn", "q.qlogo.cn")

AVATAR_DIR = Path("uploads/avatars")
AVATAR_MAX_BYTES = 2 * 1024 * 1024
AVATAR_EXTENSIONS = {".jpg", ".jpeg", ".png"}


def _avatar_url(value: Any) -> str:
    """给站内头像追加 mtime 版本号，避免上传后浏览器继续使用旧缓存。"""
    text_value = str(value or "")
    if not text_value.startswith("/uploads/avatars/"):
        return text_value
    name = text_value[len("/uploads/avatars/") :]
    path = AVATAR_DIR / name
    try:
        if path.is_file():
            return f"{text_value}?v={int(path.stat().st_mtime)}"
    except OSError:
        pass
    return text_value


def _qq_avatar_fresh(qq: Any) -> str:
    """QQ 头像在腾讯 CDN 上可能长期缓存；每次读取加版本参数，确保跟随 QQ 头像更新。"""
    base = _qq_avatar(qq)
    if not base:
        return ""
    return f"{base}&v={int(time.time())}"


def _avatar_for_user(user: dict[str, Any]) -> str:
    stored = user.get("avatar") or ""
    if is_allowed_avatar(stored) and stored.startswith("/uploads/avatars/"):
        return _avatar_url(stored)
    if is_allowed_avatar(stored) and stored.startswith("https://"):
        qq = user.get("qq")
        return _qq_avatar_fresh(qq) if qq else f"{stored}&v={int(time.time())}"
    return _qq_avatar_fresh(user.get("qq"))


def _avatar_ext(filename: str | None) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext == ".jpeg":
        ext = ".jpg"
    return ext


async def _check_second_factor(db: AsyncSession, cid: str, code: Any) -> str | None:
    """开启 2FA 时，关键信息修改必须携带有效的 6 位动态码。"""
    try:
        state = await twofa.get_state(db, cid)
    except Exception:
        return "二级验证服务暂不可用"
    if not state or not int(state.get("two_factor_enabled") or 0):
        return None
    if not code:
        return "请输入二级验证码"
    secret = twofa.decrypt_secret(state.get("two_factor_secret"))
    if not twofa.verify_totp(secret, code):
        return "二级验证码错误"
    return None


def is_allowed_avatar(value: Any) -> bool:
    """头像字段白名单：空串（恢复默认）/ `/uploads/avatars/...` / QQ 头像 CDN。"""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if text == "":
        return True
    if text.startswith(ALLOWED_AVATAR_PREFIXES):
        # 目录内文件名不含该前缀时拒绝（防 `/uploads/avatars/../../x`）
        rest = text[len("/uploads/avatars/") :]
        return rest != "" and "/" not in rest and "\\" not in rest and ".." not in rest
    if text.startswith("https://"):
        from urllib.parse import urlparse

        host = (urlparse(text).hostname or "").lower()
        return host in ALLOWED_AVATAR_HOSTS
    return False


def _ok(data: Any = None, message: str | None = None) -> JSJSONResponse:
    body: dict[str, Any] = {"success": True}
    if data is not None:
        body["data"] = data
    if message is not None:
        body["message"] = message
    return JSJSONResponse(body)


def _fail(status_code: int, message: str) -> JSJSONResponse:
    return JSJSONResponse({"success": False, "message": message}, status_code=status_code)


def _upload_failure() -> JSJSONResponse:
    """multer 抛错（白名单外扩展名 / 超过大小上限）→ Node 全局错误处理 500。"""
    return _fail(500, "服务器内部错误")


def _js_string(value: Any) -> str:
    """等价 JS `String(value)`（用于模板字符串插值）。"""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _qq_avatar(qq: Any) -> str:
    """头像只能来自绑定的 QQ 号；未绑定 QQ 时返回空字符串（前端显示默认头像）。"""
    text = str(qq or "").strip()
    if not text:
        return ""
    return f"https://q1.qlogo.cn/g?b=qq&nk={text}&s=100"


# FlightLog 没有独立 role 字段；管制呼号使用 ICAO_设施后缀（如 ZBAA_TWR / ZSHA_CT）。
_CONTROLLER_CALLSIGN_RE = re.compile(
    r"_(DEL|GND|TWR|APP|CTR|FSS|OBS|AP|TW|CT|AT|OB)$",
    re.IGNORECASE,
)


async def _online_hours(db: AsyncSession, cid: str) -> dict[str, float]:
    """从 FlightLog 的上下线时间计算真实在线时长，不依赖 FlightPlan.flightTime。

    过滤规则：
    - offlineAt 为空（仍在线/异常断线未补）不计；
    - offlineAt <= createdAt（负数/零时长）不计；
    - 管制呼号按设施后缀归入管制时长，其余归入连飞时长。
    """
    flight_seconds = 0
    controller_seconds = 0
    try:
        rows = (
            await db.execute(
                text(
                    "SELECT callsign, createdAt, offlineAt FROM `FlightLog` "
                    "WHERE userId = :cid AND offlineAt IS NOT NULL "
                    "AND offlineAt > createdAt"
                ),
                {"cid": str(cid)},
            )
        ).all()
        for row in rows:
            item = row._mapping
            callsign = str(item.get("callsign") or "").strip().upper()
            created = item.get("createdAt")
            offline = item.get("offlineAt")
            if not created or not offline:
                continue
            seconds = (offline - created).total_seconds()
            if seconds <= 0:
                continue
            if _CONTROLLER_CALLSIGN_RE.search(callsign):
                controller_seconds += seconds
            else:
                flight_seconds += seconds
    except Exception as exc:  # noqa: BLE001 - 旧库可能尚未同步 offlineAt 列
        log.warning("[profile.py] FlightLog 在线时长查询失败: %s", exc)
    # TODO(兼容旧库): 若线上 FlightLog 尚未迁移 offlineAt，需要先执行 FSD 的
    # FlightLog 迁移；此处不伪造数据，查询失败时返回 0.00，避免接口 500。
    return {
        "totalFlightHours": round(flight_seconds / 3600, 2),
        "totalControllerHours": round(controller_seconds / 3600, 2),
    }


def _zh_now() -> str:
    """`new Date().toLocaleString('zh-CN')`（月/日不补零，与 Node ICU 输出一致）。"""
    return zh_locale(dt.datetime.now())


async def _read_json(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


async def _binding_summary(db: AsyncSession, cid: str, legacy_qq: Any) -> dict[str, Any]:
    """个人中心绑定摘要；任何情况下都不返回完整 QQ。"""
    try:
        from app.services.qq_binding import get_status

        status = await get_status(db, cid)
        return {
            "qqBound": bool(status.get("bound")),
            "qqMasked": status.get("qqMasked"),
            "boundAt": status.get("boundAt"),
            "legacyQqMasked": status.get("legacyQqMasked"),
        }
    except Exception:  # noqa: BLE001 - 绑定表未迁移时不影响基础资料
        legacy = str(legacy_qq or "").strip()
        return {
            "qqBound": False,
            "qqMasked": None,
            "boundAt": None,
            "legacyQqMasked": mask_qq(legacy) if legacy else None,
        }


# ==================== GET / 个人信息 ====================
@router.get("")
async def get_profile(
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    try:
        user = await ps.get_profile(db, current.cid)
        if not user:
            return _fail(404, "用户不存在")
        hours = await _online_hours(db, current.cid)
        binding = await _binding_summary(db, current.cid, user.get("qq"))
        return _ok(
            {
                "cid": user.get("cid"),
                "username": user.get("username"),
                "rating": int(user.get("rating") or 0),
                "permissions": user.get("permissions") or "",
                "fsdLevel": int(user.get("fsdLevel") or 0),
                "email": user.get("email"),
                "qq": None,
                "qqMasked": binding.get("qqMasked"),
                "qqBound": binding.get("qqBound"),
                "boundAt": binding.get("boundAt"),
                "legacyQqMasked": binding.get("legacyQqMasked"),
                "avatar": _avatar_for_user(user),
                "bgImage": BG_PUBLIC_URL if (user.get("bgImage") or "") else "",
                "createdAt": user.get("createdAt"),
                "twoFactorEnabled": bool(user.get("two_factor_enabled") or 0),
                "totalFlightHours": hours["totalFlightHours"],
                "totalControllerHours": hours["totalControllerHours"],
            }
        )
    except Exception as exc:  # noqa: BLE001
        log.error("[profile.py] %s", exc)
        return _fail(500, MESSAGE_OPERATION_FAILED)


# ==================== GET /bg-image 鉴权读取背景图 ====================
@router.get("/bg-image")
async def get_bg_image(
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> Any:
    """只允许当前登录用户读取自己的背景图，避免 /uploads 文件名被公开枚举。"""
    try:
        url = await ps.get_bg_image(db, current.cid)
        path = pu.background_path_for_url(url, current.cid)
        if path is None or not path.is_file():
            return _fail(404, "背景图不存在")
        return FileResponse(
            path,
            headers={
                "Cache-Control": "private, no-store, max-age=0",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except Exception as exc:  # noqa: BLE001
        log.error("[profile.py] %s", exc)
        return _fail(500, MESSAGE_OPERATION_FAILED)


# ==================== PUT / 修改密码 ====================
@router.put("")
async def update_password(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    try:
        body = await _read_json(request)
        old_password = body.get("oldPassword")
        new_password = body.get("newPassword")

        user = await ps.get_profile(db, current.cid)
        if not user:
            return _fail(404, "用户不存在")

        # 安全（2026-10-25 审计 P1-1）：改密码必须校验原密码
        if new_password:
            if not old_password:
                return _fail(400, "修改密码需要提供当前密码")
            if not isinstance(old_password, str) or not isinstance(new_password, str):
                # Node: bcrypt.compare(number, hash) 抛错 → catch → 500
                return _fail(500, MESSAGE_OPERATION_FAILED)
            stored_hash = await ps.get_password_hash(db, current.cid)
            if stored_hash is None:
                # Node: findUserWithCredentials(cid).password → null 上取属性 → 抛错 → 500
                return _fail(500, MESSAGE_OPERATION_FAILED)
            if not verify_password(old_password, stored_hash):
                return _fail(400, "当前密码错误")

            # 安全（P2-1）：改密同样要过密码策略（历史上只有注册/重置走了校验）
            pw_err = validate_password(new_password)
            if pw_err:
                return _fail(400, pw_err)

            second_factor_error = await _check_second_factor(
                db, current.cid, body.get("twoFactorCode")
            )
            if second_factor_error:
                return _fail(400, second_factor_error)

            await ps.update_password(
                db,
                current.cid,
                hash_password(new_password),
                sha256_hex(new_password),
            )
            # 安全（P1-2）：改密后前移 token_epoch → 该用户全部旧 token 立即失效
            # （被盗 token 无法继续使用，也无法通过 /auth/refresh 续期）。
            token_state.bump_token_epoch(current.cid)
            # 同时签发一枚新 token 返回，让「本次改密」的会话可以平滑继续：
            # 前端可选采用 data.token；不采用则下次请求 401 → 重新登录。
            fresh_token = sign_token(
                {
                    "cid": user.get("cid") or current.cid,
                    "username": user.get("username") or "",
                    "rating": user.get("rating") or 0,
                    "permissions": user.get("permissions") or "",
                    "fsdLevel": user.get("fsdLevel") or 0,
                }
            )
            # 发送密码修改安全通知（失败静默）
            email = user.get("email")
            if email:
                ip = request.headers.get("x-forwarded-for") or (
                    request.client.host if request.client else ""
                ) or ""
                mailer.fire_and_forget(
                    mailer.send_security_alert(
                        str(email),
                        {
                            "action": "密码修改",
                            "detail": "您在个人中心修改了登录密码。",
                            "time": _zh_now(),
                            "ip": ip,
                        },
                    )
                )
            response = JSJSONResponse(
                {
                    "success": True,
                    "message": "更新成功",
                    "data": {"token": fresh_token},
                },
                headers={"X-Renewed-Token": fresh_token},
            )
            set_auth_cookies(response, request, fresh_token)
            return response

        return _ok(message="更新成功")
    except Exception as exc:  # noqa: BLE001
        log.error("[profile.py] %s", exc)
        return _fail(500, MESSAGE_OPERATION_FAILED)


# ==================== POST /avatar 上传头像（本地持久化） ====================
@router.post("/avatar")
async def upload_avatar(
    avatar: UploadFile | None = File(None),
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    if avatar is None:
        return _fail(400, "请选择头像图片")
    ext = _avatar_ext(avatar.filename)
    if ext not in AVATAR_EXTENSIONS:
        return _fail(400, "仅支持 JPG / PNG 图片")

    raw = await avatar.read(AVATAR_MAX_BYTES + 1)
    if len(raw) > AVATAR_MAX_BYTES:
        return _fail(400, "头像不能超过 2MB")
    if not pu.is_image_buffer(raw[:16]):
        return _fail(400, "文件内容不是有效图片")
    is_jpeg = raw[:3] == b"\xff\xd8\xff"
    is_png = raw[:4] == b"\x89PNG"
    if ext == ".png" and not is_png:
        return _fail(400, "文件扩展名与内容不一致")
    if ext == ".jpg" and not is_jpeg:
        return _fail(400, "文件扩展名与内容不一致")

    AVATAR_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{current.cid}{ext}"
    dest = AVATAR_DIR / filename
    temp = dest.with_suffix(".tmp")
    try:
        temp.write_bytes(raw)
        temp.replace(dest)
        # 只保留当前格式，避免 jpg/png 切换后残留旧文件。
        for other in (".jpg", ".png"):
            if other != ext:
                try:
                    (AVATAR_DIR / f"{current.cid}{other}").unlink()
                except FileNotFoundError:
                    pass
        url = f"/uploads/avatars/{filename}"
        await ps.set_avatar(db, current.cid, url)
        return _ok({"avatar": _avatar_url(url)}, message="头像已更新")
    except Exception as exc:  # noqa: BLE001
        log.error("[profile.py] 上传头像失败: %s", exc)
        try:
            temp.unlink()
        except OSError:
            pass
        return _fail(500, MESSAGE_OPERATION_FAILED)


# ==================== PUT /info 更新资料 ====================
@router.put("/info")
async def update_info(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    try:
        body = await _read_json(request)
        data: dict[str, Any] = {}

        # 安全（2026-08-07）：禁止通过 /info 直接改邮箱
        if "email" in body:
            return _fail(400, "邮箱修改请使用「邮箱验证」流程")

        if "avatar" in body:
            return _fail(400, "头像跟随绑定 QQ 自动生成，不支持自定义头像")

        if "qq" in body:
            if bool(getattr(settings, "QQ_BIND_ENABLED", False)):
                return JSJSONResponse(
                    {
                        "success": False,
                        "message": "请通过 QQ 绑定流程修改绑定",
                        "code": "QQ_BIND_REQUIRED",
                    },
                    status_code=409,
                )
            qq = body.get("qq")
            if qq is None:
                return _fail(500, MESSAGE_OPERATION_FAILED)
            qq = str(qq).strip()
            if qq and not re.fullmatch(r"\d{5,12}", qq):
                return _fail(400, "QQ 号格式不正确")
            data["qq"] = qq
            # 修改 QQ 时同步新的 QQ 头像；若 QQ 未变化则保留已上传的自定义头像。
            existing_user = await ps.get_profile(db, current.cid)
            existing_qq = str((existing_user or {}).get("qq") or "")
            current_avatar = str((existing_user or {}).get("avatar") or "")
            if qq != existing_qq or not current_avatar.startswith("/uploads/avatars/"):
                data["avatar"] = _qq_avatar(qq)

        await ps.update_info(db, current.cid, data)

        user = await ps.get_info_result(db, current.cid)
        if user is None:
            return _fail(500, MESSAGE_OPERATION_FAILED)
        return _ok(
            {
                "cid": user.get("cid"),
                "username": user.get("username"),
                "rating": int(user.get("rating") or 0),
                "fsdLevel": int(user.get("fsdLevel") or 0),
                # User 表无 fsdType 列，Node `user.fsdType ?? 'PILOT'` 恒为 'PILOT'
                "fsdType": user.get("fsdType") or "PILOT",
                "email": user.get("email"),
                "qq": None,
                "qqMasked": mask_qq(user.get("qq")),
                "avatar": _avatar_for_user(user),
            },
            message="已更新",
        )
    except Exception as exc:  # noqa: BLE001
        log.error("[profile.py] %s", exc)
        return _fail(500, MESSAGE_OPERATION_FAILED)


# ==================== POST /bg-image 上传背景图 ====================
@router.post("/bg-image")
async def upload_bg_image(
    bgImage: UploadFile | None = File(None),
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    try:
        if bgImage is None or not (bgImage.filename or ""):
            return _fail(400, "请选择图片")

        # 每日配额必须在落盘前消耗：旧逻辑先保存再数目录，且旧图会被删除，配额实际永不生效
        if not await pu.consume_bg_daily_quota(current.cid):
            return JSJSONResponse(
                {"success": False, "message": "更换背景图过于频繁，请明天再试"},
                status_code=429,
            )

        try:
            filename = await pu.save_background(current.cid, bgImage)
        except pu.UploadRejected:
            return _upload_failure()
        except pu.ImageTooLarge:
            return _fail(400, "图片尺寸过大，请使用不超过 12000px、4000 万像素的图片")
        except pu.NotAnImage:
            return _fail(400, "文件内容不是有效图片")

        new_file = (pu.BG_DIR / filename).resolve()
        old_url = await ps.get_bg_image(db, current.cid)
        if old_url is None:
            pu.remove_file(new_file)
            return _fail(500, MESSAGE_OPERATION_FAILED)

        try:
            # 先提交数据库，再删旧文件；数据库失败时删除新文件，避免新旧都丢失或落盘孤儿
            await ps.set_bg_image(db, current.cid, "/uploads/backgrounds/" + filename)
        except Exception:
            pu.remove_file(new_file)
            raise

        old_file = pu.background_path_for_url(old_url, current.cid)
        if old_file is not None and old_file != new_file:
            pu.remove_file(old_file)

        return _ok({"bgImage": BG_PUBLIC_URL}, message="背景图已更新")
    except Exception as exc:  # noqa: BLE001
        log.error("[profile.py] %s", exc)
        return _fail(500, MESSAGE_OPERATION_FAILED)


# ==================== DELETE /bg-image 恢复默认背景 ====================
@router.delete("/bg-image")
async def delete_bg_image(
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    try:
        old_url = await ps.get_bg_image(db, current.cid)
        if old_url is None:
            # Node: prisma.user.update(...) 在用户不存在时抛错 → 500「操作失败」
            return _fail(500, MESSAGE_OPERATION_FAILED)
        # 先清数据库，成功后再删文件；数据库失败时保留文件，避免 DB 指向已删除路径
        await ps.set_bg_image(db, current.cid, "")
        old_file = pu.background_path_for_url(old_url, current.cid)
        if old_file is not None:
            pu.remove_file(old_file)
        return _ok(message="已恢复默认背景")
    except Exception as exc:  # noqa: BLE001
        log.error("[profile.py] %s", exc)
        return _fail(500, MESSAGE_OPERATION_FAILED)


# ==================== POST /send-verify 发送邮箱验证码 ====================
@router.post("/send-verify", dependencies=[Depends(profile_send_limiter)])
async def send_verify(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_verified_user),
) -> JSJSONResponse:
    try:
        body = await _read_json(request)
        email = body.get("email")
        if not email:
            return _fail(400, "缺少邮箱")

        user = await ps.get_profile(db, current.cid)
        if not user:
            return _fail(404, "用户不存在")

        if not isinstance(email, str):
            # Node: email.toLowerCase() 抛错 → catch → 500「操作失败」
            return _fail(500, MESSAGE_OPERATION_FAILED)

        # 安全（F-07）：按目标邮箱 60 秒冷却（共享存储，跨 worker），防止对任意邮箱反复轰炸。
        email_key = (
            "profile-send-verify-email:"
            + hashlib.sha256(email.lower().encode("utf-8")).hexdigest()[:32]
        )
        try:
            hits, left = await rate_limit_store.increment(email_key, 60)
            if hits > 1:
                return _fail(429, f"发送过于频繁，请 {max(int(left), 1)} 秒后重试")
        except Exception:  # noqa: BLE001 - 与现有速率限制一致：存储故障时 fail-open
            pass

        # 6 位随机验证码（crypto，不用 Math.random）
        code = mailer.generate_code()
        expires = dt.datetime.utcnow() + dt.timedelta(milliseconds=10 * 60 * 1000)

        # 安全（2026-10-25 审计 P2-3）：验证码与目标邮箱绑定存储
        # Node: resetCode = `${email.toLowerCase()}|${code}`
        await ps.store_reset_code(db, current.cid, f"{email.lower()}|{code}", expires)
        try:
            # 新验证码 = 重新给 5 次尝试额度（不再沿用旧码的失败计数）。
            await rate_limit_store.reset_key(f"profile-verify-attempt:{current.cid}")
        except Exception:  # noqa: BLE001
            pass

        # 发送邮件放到后台任务：接口先返回，SMTP 延迟不再计入用户等待
        async def _mail_job() -> None:
            try:
                await mailer.send_verify_code(str(email), code, "邮箱验证")
            except Exception as mail_exc:  # noqa: BLE001
                log.warning("[profile.py] 验证码邮件发送失败: %s", mail_exc)

        mailer.fire_and_forget_thread(_mail_job)

        return _ok(message="验证码已发送")
    except Exception as exc:  # noqa: BLE001
        log.error("[profile.py] %s", exc)
        return _fail(500, MESSAGE_OPERATION_FAILED)


# ==================== POST /verify-email 校验并绑定邮箱 ====================
@router.post("/verify-email", dependencies=[Depends(profile_verify_limiter)])
async def verify_email(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_verified_user),
) -> JSJSONResponse:
    try:
        body = await _read_json(request)
        email = body.get("email")
        code = body.get("code")
        if not email or not code:
            return _fail(400, "缺少参数")

        user = await ps.get_reset_row(db, current.cid)
        if user is None:
            return _fail(404, "用户不存在")

        # 安全（F-07）：账号级验证码尝试上限 5 次 / 10 分钟（共享存储，多 worker 一致）。
        attempt_key = f"profile-verify-attempt:{current.cid}"
        try:
            attempts, _left = await rate_limit_store.increment(attempt_key, 10 * 60)
            if attempts > 5:
                return _fail(429, "验证码尝试次数过多，请稍后重试")
        except Exception:  # noqa: BLE001 - 存储故障时 fail-open
            pass

        if not isinstance(email, str):
            # Node: email.toLowerCase() 抛错 → catch → 500「操作失败」
            return _fail(500, MESSAGE_OPERATION_FAILED)

        # 安全（2026-10-25 审计 P2-3）：验证码与目标邮箱绑定 + 邮箱唯一性校验
        expected = user.get("resetCode") or ""
        parts = str(expected).split("|")
        bound_email = parts[0]
        bound_code = parts[1] if len(parts) > 1 else None

        # Node 用严格相等（!==）：类型不同即视为错误
        if bound_code != code or bound_email != email.lower():
            return _fail(400, "验证码错误")

        expires = user.get("resetCodeExpires")
        if expires is not None and hasattr(expires, "replace"):
            expires_naive = expires.replace(tzinfo=None) if expires.tzinfo else expires
            if dt.datetime.utcnow() > expires_naive:
                return _fail(400, "验证码已过期")

        taken = await ps.find_cid_by_email(db, email)
        if taken is not None and str(taken) != str(current.cid):
            return _fail(400, "该邮箱已被其他账号使用")

        second_factor_error = await _check_second_factor(
            db, current.cid, body.get("twoFactorCode")
        )
        if second_factor_error:
            return _fail(400, second_factor_error)

        await ps.set_email_verified(db, current.cid, email)
        try:
            await rate_limit_store.reset_key(attempt_key)
        except Exception:  # noqa: BLE001
            pass
        return _ok(message="邮箱验证成功")
    except Exception as exc:  # noqa: BLE001
        log.error("[profile.py] %s", exc)
        return _fail(500, MESSAGE_OPERATION_FAILED)


__all__ = ["router"]
