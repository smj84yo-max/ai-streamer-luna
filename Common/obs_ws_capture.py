from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import websockets


@dataclass(frozen=True)
class ObsConfig:
    host: str = "127.0.0.1"
    port: int = 4455
    password: str = ""
    source_name: str = ""


class ObsCaptureError(RuntimeError):
    pass


def _b64_sha256(data: bytes) -> str:
    return base64.b64encode(hashlib.sha256(data).digest()).decode("utf-8")


def _make_auth(password: str, salt: str, challenge: str) -> str:
    secret = _b64_sha256((password + salt).encode("utf-8"))
    return _b64_sha256((secret + challenge).encode("utf-8"))


async def _capture_once(cfg: ObsConfig, *, out_path: Path, width: int = 1280, height: int = 720) -> Path:
    uri = f"ws://{cfg.host}:{int(cfg.port)}"
    async with websockets.connect(uri, max_size=20_000_000) as ws:
        hello = json.loads(await ws.recv())
        if hello.get("op") != 0:
            raise ObsCaptureError("OBS hello 메시지 형식이 아닙니다")

        auth = (hello.get("d") or {}).get("authentication")
        auth_str: Optional[str] = None
        if isinstance(auth, dict) and auth.get("challenge") and auth.get("salt"):
            if not cfg.password:
                raise ObsCaptureError("OBS 비밀번호가 필요합니다")
            auth_str = _make_auth(cfg.password, auth["salt"], auth["challenge"])

        identify = {"op": 1, "d": {"rpcVersion": 1}}
        if auth_str:
            identify["d"]["authentication"] = auth_str
        await ws.send(json.dumps(identify))

        identified = json.loads(await ws.recv())
        if identified.get("op") != 2:
            raise ObsCaptureError("OBS Identify 실패")

        if not cfg.source_name:
            raise ObsCaptureError("OBS Source Name이 비어있습니다")

        req_id = "cap"
        req = {
            "op": 6,
            "d": {
                "requestType": "GetSourceScreenshot",
                "requestId": req_id,
                "requestData": {
                    "sourceName": cfg.source_name,
                    "imageFormat": "png",
                    "imageWidth": int(width),
                    "imageHeight": int(height),
                },
            },
        }
        await ws.send(json.dumps(req))

        while True:
            msg = json.loads(await ws.recv())
            if msg.get("op") != 7:
                continue
            d = msg.get("d") or {}
            if d.get("requestId") != req_id:
                continue
            status = d.get("requestStatus") or {}
            if not status.get("result"):
                raise ObsCaptureError(str(status.get("comment") or "OBS 캡처 요청 실패"))
            data = d.get("responseData") or {}
            image_data = (data.get("imageData") or "").strip()
            if not image_data:
                raise ObsCaptureError("OBS 캡처 결과가 비어있습니다")
            if "," in image_data:
                image_data = image_data.split(",", 1)[1]
            raw = base64.b64decode(image_data)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(raw)
            return out_path


def capture_screenshot(cfg: ObsConfig, *, out_path: str, width: int = 1280, height: int = 720) -> str:
    p = Path(out_path)
    return str(asyncio.run(_capture_once(cfg, out_path=p, width=width, height=height)))

