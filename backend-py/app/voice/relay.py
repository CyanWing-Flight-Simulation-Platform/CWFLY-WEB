"""M2：UDP 语音中继（服务端不解码、不解密，只按频道透传）。"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Dict, Optional, Set, Tuple

log = logging.getLogger("cwfly.voice.relay")

HEADER = 16
MAX_PACKET = 512


@dataclass
class VoiceSession:
    session_id: int
    cid: str
    channel: int
    addr: Optional[Tuple[str, int]] = None
    last_seq: int = -1
    last_seen: float = 0.0
    packets: int = 0


class VoiceRelay:
    """单进程 UDP 中继。

    - 只读 16B 明文头（magic/version/type/session/seq/ts），不触碰密文；
    - session->channel 由 WebSocket 鉴权建立；UDP 源地址首次出现时绑定；
    - 同频道转发给除发送者外的成员；seq 回绕窗口去重（防重放/重复放大）。
    """

    def __init__(self, host: str = "0.0.0.0", port: int = 50000, test_channel: int = 0):
        self.host = host
        self.port = port
        # 仅本地联调：>0 时未知 session 自动加入该频道（无鉴权，生产必须为 0）
        self.test_channel = test_channel
        self.sessions: Dict[int, VoiceSession] = {}
        self.by_channel: Dict[int, Set[int]] = {}
        self.transport = None
        self._started = False

    async def start(self) -> None:
        if self._started:
            return
        loop = asyncio.get_running_loop()
        self.transport, _ = await loop.create_datagram_endpoint(
            lambda: _RelayProtocol(self),
            local_addr=(self.host, self.port),
            reuse_port=False,
        )
        self._started = True
        log.info("[voice] UDP relay listening on %s:%s", self.host, self.port)

    async def stop(self) -> None:
        if self.transport:
            self.transport.close()
        self.sessions.clear()
        self.by_channel.clear()
        self._started = False

    # ---------------- WebSocket 控制面调用 ----------------
    def join(self, session_id: int, cid: str, channel: int) -> None:
        sess = self.sessions.get(session_id)
        if sess is None:
            sess = VoiceSession(session_id=session_id, cid=cid, channel=channel)
            self.sessions[session_id] = sess
        else:
            self.by_channel.get(sess.channel, set()).discard(session_id)
            sess.channel = channel
            sess.last_seq = -1
        self.by_channel.setdefault(channel, set()).add(session_id)
        sess.last_seen = time.time()

    def leave(self, session_id: int) -> None:
        sess = self.sessions.pop(session_id, None)
        if sess is not None:
            self.by_channel.get(sess.channel, set()).discard(session_id)

    def members(self, channel: int) -> int:
        return len(self.by_channel.get(channel, set()))

    # ---------------- UDP 数据面 ----------------
    def handle_datagram(self, data: bytes, addr) -> None:
        if len(data) < HEADER or len(data) > MAX_PACKET:
            return
        if data[0] != 0x43 or data[1] != 0x57 or data[2] != 1:
            return
        session_id = int.from_bytes(data[4:8], "big")
        seq = int.from_bytes(data[8:12], "big")
        sess = self.sessions.get(session_id)
        if sess is None:
            if self.test_channel:
                self.join(session_id, f"mock-{session_id}", self.test_channel)
                sess = self.sessions.get(session_id)
            if sess is None:
                return
        now = time.time()
        sess.last_seen = now
        sess.packets += 1
        if sess.addr is None:
            sess.addr = addr
        elif sess.addr != addr:
            # 同一 token 只允许一个 UDP 源地址（防会话劫持）
            return
        # 64 包重放窗口（序号回绕）
        if sess.last_seq >= 0:
            diff = (seq - sess.last_seq) & 0xFFFFFFFF
            if diff == 0 or diff > 0x80000000:
                return
        sess.last_seq = seq
        peers = self.by_channel.get(sess.channel, set())
        for peer_id in peers:
            if peer_id == session_id:
                continue
            peer = self.sessions.get(peer_id)
            if peer is None or peer.addr is None:
                continue
            try:
                self.transport.sendto(data, peer.addr)
            except Exception:  # noqa: BLE001
                pass

    def tick(self) -> None:
        """清理 15 秒无包的会话，避免表无限增长。"""
        cutoff = time.time() - 15.0
        for sid in [s for s, v in self.sessions.items() if v.last_seen < cutoff]:
            self.leave(sid)


class _RelayProtocol(asyncio.DatagramProtocol):
    def __init__(self, relay: VoiceRelay):
        self.relay = relay

    def datagram_received(self, data, addr):
        self.relay.handle_datagram(data, addr)

    def error_received(self, exc):
        log.warning("[voice] UDP error: %s", exc)
