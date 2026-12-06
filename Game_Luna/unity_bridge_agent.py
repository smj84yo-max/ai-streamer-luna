import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from Common.ai_core import AIStreamer
from Common.config import OPENAI_API_KEY


@dataclass
class BridgeConfig:
    bridge_path: Path
    offset_path: Path
    poll_interval_sec: float = 0.25
    speaker_id: str = "루나"
    min_cooldown_sec: float = 0.9


class UnityBridgeAgent:
    def __init__(
        self,
        *,
        bridge_path: str,
        offset_path: str,
        poll_interval_sec: float = 0.25,
        enable_vts: bool = False,
    ):
        self.cfg = BridgeConfig(
            bridge_path=Path(bridge_path),
            offset_path=Path(offset_path),
            poll_interval_sec=float(poll_interval_sec),
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_react_ts = 0.0
        self._ai = AIStreamer(api_key=OPENAI_API_KEY)
        self._enable_vts = bool(enable_vts)
        self._vts = None

    def start(self) -> None:
        self._stop.clear()
        if self._enable_vts:
            try:
                from Common.vts_connector import VTSConnector

                self._vts = VTSConnector()
            except Exception:
                self._vts = None

        t = threading.Thread(target=self._loop, daemon=True)
        self._thread = t
        t.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            try:
                self._thread.join(1.0)
            except Exception:
                pass
        self._thread = None

    def _read_offset(self) -> int:
        try:
            if self.cfg.offset_path.exists():
                raw = self.cfg.offset_path.read_text(encoding="utf-8").strip()
                return int(raw) if raw else 0
        except Exception:
            return 0
        return 0

    def _write_offset(self, off: int) -> None:
        try:
            self.cfg.offset_path.parent.mkdir(parents=True, exist_ok=True)
            self.cfg.offset_path.write_text(str(int(off)), encoding="utf-8")
        except Exception:
            pass

    def _append_bridge(self, payload: dict) -> None:
        p = self.cfg.bridge_path
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def _loop(self) -> None:
        off = self._read_offset()

        while not self._stop.is_set():
            try:
                p = self.cfg.bridge_path
                if not p.exists():
                    time.sleep(self.cfg.poll_interval_sec)
                    continue

                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    if off > 0:
                        try:
                            f.seek(off)
                        except Exception:
                            off = 0
                            f.seek(0)

                    while True:
                        line = f.readline()
                        if not line:
                            break
                        off = f.tell()
                        self._handle_line(line)

                self._write_offset(off)
            except Exception:
                pass

            time.sleep(self.cfg.poll_interval_sec)

    def _handle_line(self, line: str) -> None:
        raw = (line or "").strip()
        if not raw:
            return

        if not raw.startswith("{"):
            return

        try:
            obj = json.loads(raw)
        except Exception:
            return

        if str(obj.get("type") or "").strip() != "viewer_chat":
            return

        sender = str(obj.get("sender") or "").strip()
        text = str(obj.get("text") or "").strip()
        if not text:
            return

        now = time.time()
        if (now - float(self._last_react_ts or 0.0)) < float(self.cfg.min_cooldown_sec):
            return
        self._last_react_ts = now

        react = self._gen_luna_react(sender=sender, text=text)
        if not react:
            return

        if self._enable_vts:
            self._maybe_vts_react(react)

        self._append_bridge(
            {
                "type": "luna_react",
                "speaker": self.cfg.speaker_id,
                "sender": sender,
                "text": react,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
        )

    def _gen_luna_react(self, *, sender: str, text: str) -> str:
        if not (OPENAI_API_KEY or "").strip():
            return "응, 봤어. 지금 그 말… 기록해둘게."

        system = (
            "너는 스트리밍 게임(역전재판풍) 진행자 AI '루나'다.\n"
            "- 톤: 재치 있고 빠르며, 변호사처럼 받아치되 무례하지 않다.\n"
            "- 출력: 한국어 1~2문장, 짧고 선명하게.\n"
            "- 설명문/목록/이모지 남발 금지.\n"
            "- 시청자 채팅에 반응하고, 다음 행동을 살짝 유도한다.\n"
            "- 출력은 답변만.\n"
        )
        prompt = f"[시청자]\n{sender}: {text}\n\n루나로서 짧게 반응해."
        try:
            out = self._ai.generate_reply(
                [{"role": "user", "content": prompt}],
                system_prompt_override=system,
            )
            out = (out or "").strip()
        except Exception:
            out = ""

        out = out.replace("\r", "").strip()
        if not out:
            return "응. 그거면 충분해."
        if len(out) > 140:
            out = out[:140].rsplit(" ", 1)[0].strip() or out[:140]
        return out

    def _maybe_vts_react(self, react: str) -> None:
        if not self._vts:
            return

        r = (react or "").lower()
        keywords = ["idle", "look"]
        if "ㅋㅋ" in r or "웃" in r:
            keywords = ["laugh", "smile", "groove", "dance"]
        elif "슬" in r or "우울" in r:
            keywords = ["sad", "sulk"]
        elif "정지" in r or "잠깐" in r:
            keywords = ["stop", "idle"]

        try:
            import asyncio

            async def _go():
                await self._vts.connect()
                try:
                    hk = await self._vts.request_hotkeyList()
                except Exception:
                    hk = []
                names = [str(h.get("name") or "") for h in (hk or [])]
                pick = ""
                for k in keywords:
                    for n in names:
                        if k in n.lower():
                            pick = n
                            break
                    if pick:
                        break
                if pick:
                    await self._vts.trigger_hotkey(pick)

            asyncio.run(_go())
        except Exception:
            return

