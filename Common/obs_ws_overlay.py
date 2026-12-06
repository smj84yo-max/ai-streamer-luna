from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from dataclasses import dataclass
from typing import Any, Optional

import websockets


@dataclass(frozen=True)
class ObsOverlayConfig:
    host: str = "127.0.0.1"
    port: int = 4455
    password: str = ""

    scene_name: str = ""

    bubble_source: str = ""
    text_source: str = ""


class ObsOverlayError(RuntimeError):
    pass


def _b64_sha256(data: bytes) -> str:
    return base64.b64encode(hashlib.sha256(data).digest()).decode("utf-8")


def _make_auth(password: str, salt: str, challenge: str) -> str:
    secret = _b64_sha256((password + salt).encode("utf-8"))
    return _b64_sha256((secret + challenge).encode("utf-8"))


async def _obs_call(ws, request_type: str, request_data: dict[str, Any] | None = None, request_id: str = "req") -> dict[str, Any]:
    req = {
        "op": 6,
        "d": {
            "requestType": request_type,
            "requestId": request_id,
            "requestData": request_data or {},
        },
    }
    await ws.send(json.dumps(req))
    while True:
        msg = json.loads(await ws.recv())
        if msg.get("op") != 7:
            continue
        d = msg.get("d") or {}
        if d.get("requestId") != request_id:
            continue
        status = d.get("requestStatus") or {}
        if not status.get("result"):
            raise ObsOverlayError(str(status.get("comment") or f"OBS 요청 실패: {request_type}"))
        return d.get("responseData") or {}


async def _connect(cfg: ObsOverlayConfig):
    uri = f"ws://{cfg.host}:{int(cfg.port)}"
    ws = await websockets.connect(uri, max_size=20_000_000)
    hello = json.loads(await ws.recv())
    if hello.get("op") != 0:
        await ws.close()
        raise ObsOverlayError("OBS hello 메시지 형식이 아닙니다")

    auth = (hello.get("d") or {}).get("authentication")
    auth_str: Optional[str] = None
    if isinstance(auth, dict) and auth.get("challenge") and auth.get("salt"):
        if not cfg.password:
            await ws.close()
            raise ObsOverlayError("OBS 비밀번호가 필요합니다")
        auth_str = _make_auth(cfg.password, auth["salt"], auth["challenge"])

    identify = {"op": 1, "d": {"rpcVersion": 1}}
    if auth_str:
        identify["d"]["authentication"] = auth_str
    await ws.send(json.dumps(identify))
    identified = json.loads(await ws.recv())
    if identified.get("op") != 2:
        await ws.close()
        raise ObsOverlayError("OBS Identify 실패")
    return ws


async def _get_scene_item_id(ws, scene_name: str, source_name: str, req_id: str) -> int:
    data = await _obs_call(
        ws,
        "GetSceneItemId",
        {"sceneName": scene_name, "sourceName": source_name},
        request_id=req_id,
    )
    sid = data.get("sceneItemId")
    if sid is None:
        raise ObsOverlayError("sceneItemId를 가져오지 못했습니다")
    return int(sid)


async def _get_scene_item_list(ws, scene_name: str, req_id: str) -> list[dict[str, Any]]:
    data = await _obs_call(ws, "GetSceneItemList", {"sceneName": scene_name}, request_id=req_id)
    items = data.get("sceneItems") or []
    if not isinstance(items, list):
        return []
    return items


async def _get_group_scene_item_list(ws, group_name: str, req_id: str) -> list[dict[str, Any]]:
    data = await _obs_call(ws, "GetGroupSceneItemList", {"sceneName": group_name}, request_id=req_id)
    items = data.get("sceneItems") or []
    if not isinstance(items, list):
        return []
    return items


async def _find_scene_item(ws, *, scene_name: str, source_name: str) -> tuple[str, int] | None:
    items = await _get_scene_item_list(ws, scene_name, "list_root")
    for it in items:
        if (it.get("sourceName") or "") == source_name:
            return scene_name, int(it.get("sceneItemId"))

    for it in items:
        if not bool(it.get("isGroup")):
            continue
        group_name = it.get("sourceName")
        if not group_name:
            continue
        group_items = await _get_group_scene_item_list(ws, group_name, f"list_group_{group_name}")
        for git in group_items:
            if (git.get("sourceName") or "") == source_name:
                return str(group_name), int(git.get("sceneItemId"))

    return None


async def _set_scene_item_enabled(ws, scene_name: str, scene_item_id: int, enabled: bool, req_id: str) -> None:
    await _obs_call(
        ws,
        "SetSceneItemEnabled",
        {"sceneName": scene_name, "sceneItemId": int(scene_item_id), "sceneItemEnabled": bool(enabled)},
        request_id=req_id,
    )


async def _set_text(ws, source_name: str, text: str, req_id: str) -> None:
    await _obs_call(
        ws,
        "SetInputSettings",
        {"inputName": source_name, "inputSettings": {"text": text}, "overlay": True},
        request_id=req_id,
    )


async def _show_overlay(cfg: ObsOverlayConfig, *, text: str) -> None:
    if not cfg.bubble_source or not cfg.text_source:
        return

    ws = await _connect(cfg)
    try:
        scene_candidates: list[str] = []
        forced = (cfg.scene_name or "").strip()
        if forced:
            scene_candidates = [forced]
        else:
            scene = await _obs_call(ws, "GetCurrentProgramScene", request_id="scene")
            name = (scene.get("currentProgramSceneName") or "").strip()
            if name:
                scene_candidates.append(name)
            try:
                prev = await _obs_call(ws, "GetCurrentPreviewScene", request_id="preview")
                pnm = (prev.get("currentPreviewSceneName") or "").strip()
                if pnm and pnm not in scene_candidates:
                    scene_candidates.append(pnm)
            except Exception:
                pass
        if not scene_candidates:
            raise ObsOverlayError("현재 씬 이름을 가져오지 못했습니다")

        bubble_scene = ""
        bubble_id = 0
        text_scene = ""
        text_id = 0

        found = False
        for scn in scene_candidates:
            bubble = await _find_scene_item(ws, scene_name=scn, source_name=cfg.bubble_source)
            txt = await _find_scene_item(ws, scene_name=scn, source_name=cfg.text_source)
            if bubble is None or txt is None:
                continue
            bubble_scene, bubble_id = bubble
            text_scene, text_id = txt
            found = True
            break

        if not found:
            raise ObsOverlayError("지정한 소스가 씬/그룹에서 발견되지 않았습니다")

        await _set_text(ws, cfg.text_source, text, "set_text")
        await _set_scene_item_enabled(ws, bubble_scene, bubble_id, True, "show_bubble")
        await _set_scene_item_enabled(ws, text_scene, text_id, True, "show_text")
    finally:
        await ws.close()


async def _hide_overlay(cfg: ObsOverlayConfig) -> None:
    if not cfg.bubble_source or not cfg.text_source:
        return

    ws = await _connect(cfg)
    try:
        scene_candidates: list[str] = []
        forced = (cfg.scene_name or "").strip()
        if forced:
            scene_candidates = [forced]
        else:
            scene = await _obs_call(ws, "GetCurrentProgramScene", request_id="scene")
            name = (scene.get("currentProgramSceneName") or "").strip()
            if name:
                scene_candidates.append(name)
            try:
                prev = await _obs_call(ws, "GetCurrentPreviewScene", request_id="preview")
                pnm = (prev.get("currentPreviewSceneName") or "").strip()
                if pnm and pnm not in scene_candidates:
                    scene_candidates.append(pnm)
            except Exception:
                pass
        if not scene_candidates:
            return

        bubble_scene = ""
        bubble_id = 0
        text_scene = ""
        text_id = 0
        found = False

        for scn in scene_candidates:
            bubble = await _find_scene_item(ws, scene_name=scn, source_name=cfg.bubble_source)
            txt = await _find_scene_item(ws, scene_name=scn, source_name=cfg.text_source)
            if bubble is None or txt is None:
                continue
            bubble_scene, bubble_id = bubble
            text_scene, text_id = txt
            found = True
            break

        if not found:
            return

        await _set_scene_item_enabled(ws, bubble_scene, bubble_id, False, "hide_bubble")
        await _set_scene_item_enabled(ws, text_scene, text_id, False, "hide_text")
    finally:
        await ws.close()


def show_overlay(cfg: ObsOverlayConfig, *, text: str) -> None:
    asyncio.run(_show_overlay(cfg, text=text))


def hide_overlay(cfg: ObsOverlayConfig) -> None:
    asyncio.run(_hide_overlay(cfg))
