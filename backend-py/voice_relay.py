#!/usr/bin/env python3
"""M2：独立 UDP 语音中继进程。

用法：
python voice_relay.py --host 0.0.0.0 --port 50000

与 FastAPI 内的懒启动中继二选一：生产环境用本脚本独立部署，
FastAPI 只负责 WS 控制面与 token 签发。
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import signal

from app.voice.relay import VoiceRelay

log = logging.getLogger("cwfly.voice.relay.main")


async def run(host: str, port: int, test_channel: int = 0) -> None:
    relay = VoiceRelay(host, port, test_channel)
    await relay.start()
    stop = asyncio.Event()

    def _stop(*_: object) -> None:
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _stop)
        except NotImplementedError:
            pass
    log.info("[voice] standalone relay ready on %s:%s", host, port)
    while not stop.is_set():
        await asyncio.sleep(0.5)
        relay.tick()
    await relay.stop()
    log.info("[voice] standalone relay stopped")


def main() -> None:
    ap = argparse.ArgumentParser(description="CWFLY UDP voice relay")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=50000)
    ap.add_argument("--test-channel", type=int, default=0,
                    help="仅联调：未知 session 自动加入该频道（生产保持 0）")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    asyncio.run(run(args.host, args.port, args.test_channel))


if __name__ == "__main__":
    main()
