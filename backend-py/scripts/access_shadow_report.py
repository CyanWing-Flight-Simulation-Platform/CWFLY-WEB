#!/usr/bin/env python3
"""R0/D 硬门禁：对当前数据库全部用户 + 合成穷举做 Capability shadow 对比。

用法（在 backend-py 目录）：
    .venv/bin/python scripts/access_shadow_report.py            # 只打印摘要
    .venv/bin/python scripts/access_shadow_report.py --json     # 打印完整 JSON
    .venv/bin/python scripts/access_shadow_report.py --persist  # 落库 growth_access_shadow_runs
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sqlalchemy as sa  # noqa: E402

from app.db.session import SessionLocal  # noqa: E402
from app.services import access_engine as ae  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--persist", action="store_true")
    parser.add_argument("--by", default="cli-shadow")
    args = parser.parse_args()
    await ae.ensure_schema()
    async with SessionLocal() as db:
        rows = (
            await db.execute(sa.text("SELECT cid, username, rating, permissions FROM `User` ORDER BY CAST(cid AS UNSIGNED)"))
        ).all()
        report = ae.run_shadow_report(rows, include_synthetic=True)
        run_id = None
        if args.persist:
            run_id = await ae.record_shadow_run(db, args.by, report)
    if args.json:
        print(json.dumps({"runId": run_id, "report": report}, ensure_ascii=False, indent=2))
    else:
        summary = {
            "runId": run_id,
            "mode": report["mode"],
            "guards": report["guardCount"],
            "usersTested": report["usersTested"],
            "syntheticSnapshots": report["syntheticSnapshots"],
            "totalChecks": report["totalChecks"],
            "diffCount": report["diffCount"],
            "zeroDiff": report["zeroDiff"],
            "diffsPreview": report["diffs"][:5],
            "userProfiles": report["userProfiles"],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if report["zeroDiff"] else 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
