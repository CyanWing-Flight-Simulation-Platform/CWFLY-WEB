#!/usr/bin/env python3
"""M2 本地 UDP 中继压测/回环工具（无需 mic、opus、登录）。

前置：
  python voice_relay.py --host 0.0.0.0 --port 50000 --test-channel 122800

用法：
  python mock_voice_peer.py --relay 127.0.0.1:50000 --seconds 10

它会用两个 UDP socket 模拟 A/B 两端：
  A 发 72B 包 -> relay -> B 收；统计丢包、平均/最大/95 分位延迟。
注意：--test-channel 只用于本地联调，生产 relay 不要带该参数。
"""
from __future__ import annotations

import argparse
import random
import select
import socket
import struct
import time
from collections import defaultdict

HEADER = 16
MAGIC = b"CW\x01"


def make_packet(session: int, seq: int, payload: bytes) -> bytes:
    # magic(2) ver/type(2) session(4) seq(4) ts(4)
    h = bytearray(HEADER)
    h[0:2] = b"CW"
    h[2] = 1
    h[3] = 0
    h[4:8] = session.to_bytes(4, "big")
    h[8:12] = seq.to_bytes(4, "big")
    h[12:16] = ((seq * 960) & 0xFFFFFFFF).to_bytes(4, "big")
    return bytes(h) + payload


def main() -> None:
    ap = argparse.ArgumentParser(description="CWFLY voice relay mock peer")
    ap.add_argument("--relay", default="127.0.0.1:50000")
    ap.add_argument("--seconds", type=float, default=10.0)
    ap.add_argument("--interval", type=float, default=0.02, help="发包间隔（秒），默认 20ms")
    ap.add_argument("--drop", type=float, default=0.0, help="模拟发送端丢包比例 0~1")
    ap.add_argument("--payload", type=int, default=48, help="每包负载字节数")
    ap.add_argument("--session-a", type=int, default=0x11111111)
    ap.add_argument("--session-b", type=int, default=0x22222222)
    args = ap.parse_args()

    host, port = args.relay.rsplit(":", 1)
    addr = (host, int(port))
    sa = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sb = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sa.bind(("127.0.0.1", 0))
    sb.bind(("127.0.0.1", 0))
    sa.setblocking(False)
    sb.setblocking(False)

    # 先让 relay 认识 B 的 session/地址（relay --test-channel 模式自动注册）
    sb.sendto(make_packet(args.session_b, 0, b"\x00" * args.payload), addr)
    time.sleep(0.05)
    # A 的 keepalive 注册
    sa.sendto(make_packet(args.session_a, 0, b"\x00" * args.payload), addr)
    time.sleep(0.05)
    # 清掉初始化包
    for s in (sa, sb):
        while True:
            try:
                s.recvfrom(2048)
            except BlockingIOError:
                break

    sent = recv = 0
    seq = 1
    rng = random.Random(2024)
    send_times: dict[int, float] = {}
    latencies: list[float] = []
    bad_payload = 0
    start = time.perf_counter()
    next_send = start
    expected_payload = bytes(range(args.payload % 256)) * (args.payload // 256 + 1)
    expected_payload = expected_payload[: args.payload]

    while time.perf_counter() - start < args.seconds:
        now = time.perf_counter()
        if now >= next_send:
            next_send += args.interval
            if rng.random() >= args.drop:
                pkt = make_packet(args.session_a, seq, expected_payload)
                send_times[seq] = time.perf_counter()
                sa.sendto(pkt, addr)
                sent += 1
            seq += 1
        # 收包
        r, _, _ = select.select([sb], [], [], 0)
        if r:
            try:
                data, _ = sb.recvfrom(2048)
            except BlockingIOError:
                data = b""
            if len(data) >= HEADER and data[0:2] == b"CW":
                rseq = int.from_bytes(data[8:12], "big")
                if rseq in send_times:
                    latencies.append((time.perf_counter() - send_times.pop(rseq)) * 1000.0)
                    recv += 1
                    if data[HEADER:] != expected_payload:
                        bad_payload += 1
        time.sleep(0.001)

    # 收尾：再收 100ms 路上包
    end = time.perf_counter() + 0.1
    while time.perf_counter() < end:
        r, _, _ = select.select([sb], [], [], 0.01)
        if not r:
            continue
        try:
            data, _ = sb.recvfrom(2048)
        except BlockingIOError:
            continue
        if len(data) >= HEADER and data[0:2] == b"CW":
            rseq = int.from_bytes(data[8:12], "big")
            if rseq in send_times:
                latencies.append((time.perf_counter() - send_times.pop(rseq)) * 1000.0)
                recv += 1

    latencies.sort()
    p95 = latencies[int(len(latencies) * 0.95)] if latencies else 0.0
    loss = (sent - recv) / sent * 100.0 if sent else 0.0
    print("==== CWFLY voice relay mock ====")
    print(f"relay={args.relay} sent={sent} recv={recv} "
          f"lost={sent - recv} ({loss:.2f}%)")
    if latencies:
        print(f"latency ms: min={latencies[0]:.3f} avg={sum(latencies)/len(latencies):.3f} "
              f"p95={p95:.3f} max={latencies[-1]:.3f}")
    print(f"payload mismatch={bad_payload}")
    print("提示：--test-channel 仅本地联调使用；生产 relay 不带该参数。")


if __name__ == "__main__":
    main()
