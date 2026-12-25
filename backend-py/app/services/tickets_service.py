"""工单数据访问（对齐 Node src/routes/tickets.js）。

注意 ``Ticket.createdAt`` / ``Ticket.updatedAt`` 在 Prisma 里是 **String** 列，
Node 写入的是 ``new Date().toLocaleString('zh-CN', { hour12: false })``（zh-CN 本地时间字符串）。

安全（F-09）：附件对象级授权。
- ``TicketAttachment`` 记录每个附件的上传者 ``uploaderCid`` 与绑定工单 ``ticketId``；
- 启动 ``ensure_schema()`` 建表并把旧 ``Ticket.attachment`` 记录回填（uploaderCid=工单所有人），
  保持旧工单附件仍可被所有者 / 工单管理员访问；
- 下载授权由 ``app/routers/tickets.py`` 按「上传者 / 工单所有者 / ticket 权限」判断。
"""
from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import engine
from app.services.content_service import normalize_row
from app.services.zh_time_service import zh_now

log = logging.getLogger("cwfly.tickets_service")

TICKET_COLUMNS = (
    "id, userId, title, category, priority, content, status, assignee, reply, attachment, createdAt, updatedAt"
)
ATTACHMENT_URL_PREFIX = "/api/tickets/attachment/"
ATTACHMENT_FILENAME_RE = re.compile(r"^[a-f0-9]{32}\.(?:png|jpg|jpeg|pdf|docx)$")
ATTACHMENT_COLUMNS = "id, filename, uploaderCid, ticketId, originalName, sizeBytes, createdAt"


def attachment_filename(value: Any) -> str | None:
    """从 `/api/tickets/attachment/<uuid>.<ext>` 中取出合法文件名；不合法返回 None。"""
    text_value = str(value or "").strip()
    if not text_value.startswith(ATTACHMENT_URL_PREFIX):
        return None
    name = text_value[len(ATTACHMENT_URL_PREFIX) :]
    return name if ATTACHMENT_FILENAME_RE.fullmatch(name) else None


async def ensure_schema() -> None:
    """幂等补齐 Ticket.attachment 与 TicketAttachment（F-09 附件归属表 + 旧数据回填）。"""
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'Ticket' "
                    "AND COLUMN_NAME = 'attachment' LIMIT 1"
                )
            )
        ).first()
        if not row:
            try:
                await conn.execute(
                    text("ALTER TABLE `Ticket` ADD COLUMN `attachment` VARCHAR(255) NOT NULL DEFAULT ''")
                )
            except Exception:
                # 并发 worker 可能同时执行；列已存在时忽略
                pass

    # F-09：独立事务建附件归属表并回填旧数据；失败只告警（下载侧 fail-closed，不阻塞其它启动预热）。
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS `TicketAttachment` ("
                    "`id` int NOT NULL AUTO_INCREMENT,"
                    "`filename` varchar(64) NOT NULL,"
                    "`uploaderCid` varchar(32) NOT NULL,"
                    "`ticketId` int NULL,"
                    "`originalName` varchar(255) NOT NULL DEFAULT '',"
                    "`sizeBytes` int NOT NULL DEFAULT 0,"
                    "`createdAt` datetime(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),"
                    "PRIMARY KEY (`id`),"
                    "UNIQUE KEY `uk_ticket_attachment_filename` (`filename`),"
                    "KEY `idx_ticket_attachment_ticket` (`ticketId`),"
                    "KEY `idx_ticket_attachment_uploader` (`uploaderCid`)"
                    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
                )
            )
            rows = (
                await conn.execute(
                    text(
                        "SELECT `id`, `userId`, `attachment` FROM `Ticket` "
                        "WHERE `attachment` LIKE :prefix"
                    ),
                    {"prefix": ATTACHMENT_URL_PREFIX + "%"},
                )
            ).all()
            backfilled = 0
            for item in rows:
                mapping = item._mapping
                name = attachment_filename(mapping.get("attachment"))
                if not name:
                    continue
                result = await conn.execute(
                    text(
                        "INSERT IGNORE INTO `TicketAttachment` "
                        "(`filename`, `uploaderCid`, `ticketId`) VALUES (:f, :u, :t)"
                    ),
                    {
                        "f": name,
                        "u": str(mapping.get("userId") or ""),
                        "t": int(mapping["id"]),
                    },
                )
                backfilled += int(result.rowcount or 0)
            if backfilled:
                log.info("[tickets] 回填旧工单附件归属 %s 条", backfilled)
    except Exception as exc:  # noqa: BLE001
        log.warning("[tickets] TicketAttachment 初始化失败: %s", exc)


async def list_tickets(db: AsyncSession, user_id: str) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                f"SELECT {TICKET_COLUMNS} FROM `Ticket` WHERE userId = :uid ORDER BY id DESC"
            ),
            {"uid": user_id},
        )
    ).all()
    return [normalize_row(r) for r in rows]


async def get_ticket(db: AsyncSession, ticket_id: int) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(f"SELECT {TICKET_COLUMNS} FROM `Ticket` WHERE id = :id LIMIT 1"),
            {"id": ticket_id},
        )
    ).first()
    return normalize_row(row) if row else None


async def create_ticket(
    db: AsyncSession,
    user_id: str,
    title: Any,
    category: Any,
    priority: Any,
    content: Any,
    attachment: Any = "",
) -> dict[str, Any]:
    now = zh_now()
    result = await db.execute(
        text(
            "INSERT INTO `Ticket` (userId, title, category, priority, content, status, attachment, "
            "createdAt, updatedAt) VALUES (:userId, :title, :category, :priority, :content, "
            ":status, :attachment, :createdAt, :updatedAt)"
        ),
        {
            "userId": user_id,
            "title": title,
            "category": category or "general",
            "priority": priority or "normal",
            "content": content,
            "status": "open",
            "attachment": attachment or "",
            "createdAt": now,
            "updatedAt": now,
        },
    )
    await db.commit()
    ticket_id = int(result.lastrowid)
    return await get_ticket(db, ticket_id) or {}


async def delete_ticket(db: AsyncSession, ticket_id: int) -> None:
    await db.execute(text("DELETE FROM `Ticket` WHERE id = :id"), {"id": ticket_id})
    await db.commit()


# ==================== F-09：附件归属 ====================
async def record_attachment(
    db: AsyncSession,
    *,
    filename: str,
    uploader_cid: str,
    original_name: str = "",
    size_bytes: int = 0,
) -> None:
    """登记刚上传的附件（uploaderCid 绑定当前登录用户，ticketId 暂为空）。"""
    await db.execute(
        text(
            "INSERT INTO `TicketAttachment` "
            "(`filename`, `uploaderCid`, `originalName`, `sizeBytes`) "
            "VALUES (:f, :u, :n, :s)"
        ),
        {
            "f": filename,
            "u": str(uploader_cid or ""),
            "n": str(original_name or "")[:255],
            "s": max(0, int(size_bytes or 0)),
        },
    )
    await db.commit()


async def get_attachment(db: AsyncSession, filename: str) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                f"SELECT {ATTACHMENT_COLUMNS} FROM `TicketAttachment` "
                "WHERE `filename` = :f LIMIT 1"
            ),
            {"f": filename},
        )
    ).first()
    return dict(row._mapping) if row else None


async def bind_attachment(
    db: AsyncSession, filename: str, ticket_id: int, uploader_cid: str
) -> bool:
    """把未绑定的附件原子绑定到新建工单；返回是否绑定成功。"""
    result = await db.execute(
        text(
            "UPDATE `TicketAttachment` SET `ticketId` = :t "
            "WHERE `filename` = :f AND `uploaderCid` = :u AND `ticketId` IS NULL"
        ),
        {"t": int(ticket_id), "f": filename, "u": str(uploader_cid or "")},
    )
    await db.commit()
    return int(result.rowcount or 0) == 1


async def unlink_ticket_attachments(db: AsyncSession, ticket_id: int) -> None:
    """工单删除后解除附件与工单的绑定（上传者/管理员仍可按记录访问）。"""
    await db.execute(
        text("UPDATE `TicketAttachment` SET `ticketId` = NULL WHERE `ticketId` = :t"),
        {"t": int(ticket_id)},
    )
    await db.commit()


async def get_ticket_owner(db: AsyncSession, ticket_id: int) -> str | None:
    row = (
        await db.execute(
            text("SELECT `userId` FROM `Ticket` WHERE `id` = :id LIMIT 1"),
            {"id": int(ticket_id)},
        )
    ).first()
    return str(row._mapping["userId"]) if row is not None else None


async def find_ticket_owners_by_attachment(
    db: AsyncSession, filename: str
) -> set[str]:
    """旧数据兼容：没有 TicketAttachment 记录时，按 Ticket.attachment 反查工单所有者。"""
    rows = (
        await db.execute(
            text("SELECT `userId` FROM `Ticket` WHERE `attachment` = :u"),
            {"u": ATTACHMENT_URL_PREFIX + filename},
        )
    ).all()
    return {
        str(r._mapping["userId"])
        for r in rows
        if r._mapping.get("userId") is not None
    }


__all__ = [
    "TICKET_COLUMNS",
    "ATTACHMENT_URL_PREFIX",
    "ATTACHMENT_FILENAME_RE",
    "attachment_filename",
    "ensure_schema",
    "list_tickets",
    "get_ticket",
    "create_ticket",
    "delete_ticket",
    "record_attachment",
    "get_attachment",
    "bind_attachment",
    "unlink_ticket_attachments",
    "get_ticket_owner",
    "find_ticket_owners_by_attachment",
]
