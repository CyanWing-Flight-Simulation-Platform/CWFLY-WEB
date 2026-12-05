"""M2：UDP 语音中继（无网络桩测试）。"""
from __future__ import annotations

from app.voice.relay import VoiceRelay


class _FakeTransport:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append((bytes(data), addr))


def _pkt(session: int, seq: int, payload: bytes = b"opus") -> bytes:
    h = bytearray(16)
    h[0] = 0x43
    h[1] = 0x57
    h[2] = 1
    h[3] = 0
    h[4:8] = session.to_bytes(4, "big")
    h[8:12] = seq.to_bytes(4, "big")
    return bytes(h) + payload


def test_relay_forwards_only_channel_peers():
    r = VoiceRelay()
    r.transport = _FakeTransport()
    r.join(1, "1001", 122800)
    r.join(2, "1002", 122800)
    r.join(3, "1003", 118700)
    r.sessions[2].addr = ("127.0.0.1", 20002)
    r.sessions[3].addr = ("127.0.0.1", 20003)
    r.handle_datagram(_pkt(1, 1), ("127.0.0.1", 20001))
    assert r.sessions[1].addr == ("127.0.0.1", 20001)
    assert r.transport.sent == [(_pkt(1, 1), ("127.0.0.1", 20002))]


def test_relay_drops_replays_and_unknown_session():
    r = VoiceRelay()
    r.transport = _FakeTransport()
    r.join(1, "1001", 122800)
    r.join(2, "1002", 122800)
    r.sessions[2].addr = ("127.0.0.1", 20002)
    r.handle_datagram(_pkt(1, 10), ("127.0.0.1", 20001))
    r.handle_datagram(_pkt(1, 10), ("127.0.0.1", 20001))   # 重放
    r.handle_datagram(_pkt(99, 1), ("127.0.0.1", 20001))   # 未知会话
    assert len(r.transport.sent) == 1
