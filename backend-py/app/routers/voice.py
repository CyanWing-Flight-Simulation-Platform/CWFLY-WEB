"""M2：语音控制面（FastAPI + WebSocket）与 UDP 中继入口。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from typing import Any, Dict, Optional

import jwt as pyjwt
from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect

from app.config import settings
from app.deps import CurrentUser, get_current_user
from app.middleware.rate_limit import Limit, rate_limiter
from app.utils.json_compat import JSJSONResponse
from app.voice.relay import VoiceRelay

log = logging.getLogger("cwfly.voice")
router = APIRouter(prefix="/voice", tags=["voice"])

VOICE_TYP = "voice"
VOICE_TOKEN_TTL = 300

# COM 频率频道：channel_id = 频率 * 1000（如 122.800 -> 122800）
CHANNELS: Dict[int, str] = {
    121500: "GUARD 121.500",
    122800: "UNICOM 122.800",
    118000: "118.000",
    118700: "118.700",
    119100: "119.100",
    120500: "120.500",
    121900: "121.900",
    123450: "123.450",
    124550: "124.550",
    128800: "128.800",
}
for _freq in range(118000, 137000, 25):
    CHANNELS.setdefault(_freq, f"{(_freq / 1000):.3f}")

_voice_limiter = rate_limiter(Limit("voice-token", 60, 30, "操作过于频繁，请稍后再试"))


def _key() -> bytes:
    return hmac.new(settings.JWT_SECRET.encode(), b"voice-v1", hashlib.sha256).digest()


def _channel_key(channel_id: int) -> bytes:
    return hmac.new(_key(), f"channel:{channel_id}".encode(), hashlib.sha256).digest()[:32]


def _udp_host_port() -> tuple[str, int]:
    host = str(getattr(settings, "VOICE_UDP_HOST", "") or "0.0.0.0")
    port = int(getattr(settings, "VOICE_UDP_PORT", 50000) or 50000)
    return host, port


_relay: Optional[VoiceRelay] = None
_relay_lock = asyncio.Lock() if False else None  # 运行时创建，避免 import 时无 loop


async def _ensure_relay() -> VoiceRelay:
    global _relay, _relay_lock
    if _relay_lock is None:
        _relay_lock = asyncio.Lock()
    async with _relay_lock:
        if _relay is None:
            host, port = _udp_host_port()
            _relay = VoiceRelay(host, port)
            await _relay.start()
        return _relay


def _sign_voice_token(cid: str) -> str:
    now = int(time.time())
    payload = {
        "cid": str(cid),
        "typ": VOICE_TYP,
        "jti": secrets.token_hex(16),
        "iat": now,
        "exp": now + VOICE_TOKEN_TTL,
    }
    return pyjwt.encode(payload, _key(), algorithm="HS256")


def _verify_voice_token(token: str) -> Optional[dict[str, Any]]:
    try:
        claims = pyjwt.decode(token, _key(), algorithms=["HS256"])
    except Exception:  # noqa: BLE001
        return None
    if claims.get("typ") != VOICE_TYP or not claims.get("cid"):
        return None
    return claims


def _ok(data: Any = None) -> JSJSONResponse:
    body: dict[str, Any] = {"success": True}
    if data is not None:
        body["data"] = data
    return JSJSONResponse(body)


def _fail(code: int, message: str) -> JSJSONResponse:
    return JSJSONResponse({"success": False, "message": message}, status_code=code)


@router.post("/token", dependencies=[Depends(_voice_limiter)])
async def voice_token(
    request: Request,
    current: CurrentUser = Depends(get_current_user),
) -> Any:
    """零信任：仅凭平台 access token 换取 5 分钟语音控制 Token。"""
    token = _sign_voice_token(current.cid)
    bind_host, port = _udp_host_port()
    public_host = str(getattr(settings, "VOICE_PUBLIC_HOST", "") or "")
    if not public_host:
        public_host = request.url.hostname or bind_host
    if public_host in ("0.0.0.0", "127.0.0.1", "localhost"):
        # 开发机场景：让客户端回到请求来源地址
        public_host = request.client.host if request.client else public_host
    return _ok(
        {
            "token": token,
            "expires_in": VOICE_TOKEN_TTL,
            "udp_host": public_host,
            "udp_port": port,
            "ws_path": "/api/voice/ws",
            "channels": [{"id": k, "name": v} for k, v in sorted(CHANNELS.items())],
        }
    )


@router.get("/channels")
async def voice_channels() -> Any:
    return _ok([{"id": k, "name": v} for k, v in sorted(CHANNELS.items())])


class _Membership:
    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.session_id = 0
        self.cid = ""
        self.channel = 0
        self.muted = False

    async def send(self, obj: dict) -> None:
        try:
            await self.ws.send_text(json.dumps(obj, ensure_ascii=False))
        except Exception:  # noqa: BLE001
            pass

    async def broadcast_channel(self, relay: VoiceRelay, obj: dict) -> None:
        peers = relay.by_channel.get(self.channel, set())
        if peers:
            await _broadcast(relay, self.channel, obj)


_WS_PEERS: Dict[int, _Membership] = {}


async def _broadcast(relay: VoiceRelay, channel: int, obj: dict) -> None:
    text = json.dumps(obj, ensure_ascii=False)
    for sid in list(relay.by_channel.get(channel, set())):
        peer = _WS_PEERS.get(sid)
        if peer is not None:
            try:
                await peer.ws.send_text(text)
            except Exception:  # noqa: BLE001
                pass


@router.websocket("/ws")
async def voice_ws(ws: WebSocket, token: str = Query(default="")) -> None:
    claims = _verify_voice_token(token)
    if not claims:
        await ws.close(code=4401)
        return
    await ws.accept()
    relay = await _ensure_relay()
    member = _Membership(ws)
    member.cid = str(claims.get("cid") or "")
    member.session_id = secrets.randbits(31) or 1
    while member.session_id in relay.sessions:
        member.session_id = secrets.randbits(31) or 1
    _WS_PEERS[member.session_id] = member
    joined_channel = 0
    try:
        await member.send(
            {
                "type": "welcome",
                "session": member.session_id,
                "cid": member.cid,
                "channels": [{"id": k, "name": v} for k, v in sorted(CHANNELS.items())],
            }
        )
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            op = str(msg.get("op") or "")
            if op == "join":
                try:
                    channel = int(msg.get("channel") or 0)
                except (TypeError, ValueError):
                    continue
                if channel not in CHANNELS:
                    await member.send({"type": "error", "message": "频道无效"})
                    continue
                if joined_channel:
                    await _broadcast(
                        relay, joined_channel,
                        {"type": "peer_left", "session": member.session_id, "cid": member.cid},
                    )
                member.channel = channel
                joined_channel = channel
                relay.join(member.session_id, member.cid, channel)
                key_b64 = base64.b64encode(_channel_key(channel)).decode()
                await member.send(
                    {
                        "type": "joined",
                        "session": member.session_id,
                        "channel": channel,
                        "channel_name": CHANNELS[channel],
                        "key": key_b64,
                        "members": relay.members(channel),
                    }
                )
                await _broadcast(
                    relay, channel,
                    {
                        "type": "peer_joined",
                        "session": member.session_id,
                        "cid": member.cid,
                        "members": relay.members(channel),
                    },
                )
            elif op == "leave":
                if joined_channel:
                    relay.leave(member.session_id)
                    await _broadcast(
                        relay, joined_channel,
                        {"type": "peer_left", "session": member.session_id, "cid": member.cid},
                    )
                    joined_channel = 0
            elif op == "ptt":
                if joined_channel:
                    await _broadcast(
                        relay, joined_channel,
                        {
                            "type": "speaking",
                            "session": member.session_id,
                            "cid": member.cid,
                            "on": bool(msg.get("on")),
                        },
                    )
            elif op == "mute":
                member.muted = bool(msg.get("on"))
                if joined_channel:
                    await _broadcast(
                        relay, joined_channel,
                        {
                            "type": "mute",
                            "session": member.session_id,
                            "cid": member.cid,
                            "on": member.muted,
                        },
                    )
            elif op == "ping":
                await member.send({"type": "pong", "ts": int(time.time() * 1000)})
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("[voice] ws error: %s", exc)
    finally:
        if joined_channel:
            relay.leave(member.session_id)
            await _broadcast(
                relay, joined_channel,
                {"type": "peer_left", "session": member.session_id, "cid": member.cid},
            )
        _WS_PEERS.pop(member.session_id, None)
