#!/usr/bin/env python3
"""本地/测试环境创建可登录的测试账号（仅开发机使用）。

用法：
  cd backend-py
  .venv/bin/python tools/create_test_account.py --cid 9001 --password Test123456

脚本直接写开发库 `User` 表；生产库禁止运行。
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import text

sys.path.insert(0, ".")
from app.db.session import SessionLocal, dispose_engine  # noqa: E402
from app.utils.security import hash_password, sha256_hex  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cid", default="9001")
    ap.add_argument("--username", default="VoiceTester")
    ap.add_argument("--password", default="Test123456")
    ap.add_argument("--email", default="voice-test@localhost")
    args = ap.parse_args()

    async with SessionLocal() as db:
        row = (await db.execute(text("SELECT cid FROM `User` WHERE cid=:c"), {"c": args.cid})).first()
        payload = {
            "c": args.cid,
            "u": args.username,
            "p": hash_password(args.password),
            "h": sha256_hex(args.password),
            "e": args.email,
        }
        if row:
            await db.execute(
                text("UPDATE `User` SET username=:u, `password`=:p, fsdPasswordHash=:h, email=:e, "
                     "rating=1, fsdLevel=1 WHERE cid=:c"),
                payload,
            )
        else:
            await db.execute(
                text("INSERT INTO `User` (cid, username, `password`, rating, permissions, fsdLevel, "
                     "email, fsdPasswordHash, registerIp, registerFp, registerUserAgent, createdAt) "
                     "VALUES (:c, :u, :p, 1, '', 1, :e, :h, '127.0.0.1', '', 'dev-script', NOW())"),
                payload,
            )
        await db.commit()
        print(f"测试账号就绪：CID={args.cid} 密码={args.password}（rating=1, fsdLevel=1）")
    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
