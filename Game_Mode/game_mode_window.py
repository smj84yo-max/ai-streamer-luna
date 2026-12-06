import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from tkinter import ttk
import tkinter as tk

from Common.ai_core import AIStreamer
from Common.config import OPENAI_API_KEY


def _norm(s: str) -> str:
    t = (s or "").strip().lower()
    for ch in ("\r", "\n", "\t"):
        t = t.replace(ch, " ")
    while "  " in t:
        t = t.replace("  ", " ")
    return t


@dataclass
class SceneState:
    scene_key: str = "office"
    scene_title: str = "루나 법률사무소"


class GameModeWindow:
    def __init__(self, root: tk.Tk, *, bridge_path: str):
        self.root = root
        self.bridge_path = Path(bridge_path)
        self.offset_path = Path("F:/VTSGAME/chat_bridge/game_mode.offset")
        self.log_dir = Path("F:/ai_streamer/Broadcast_Mode/logs/game_mode")

        self.model_primary = os.getenv("GAME_MODE_MODEL", "gpt-5")
        self.model_fallback = os.getenv("GAME_MODE_FALLBACK_MODEL", "gpt-4o")

        self._ai = AIStreamer(api_key=OPENAI_API_KEY)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._queue: list[dict] = []
        self._queue_lock = threading.Lock()

        self.state = SceneState()
        self._said_by_scene: dict[str, dict[str, set[str]]] = {}
        self._last_luna_ts = 0.0
        self._min_cooldown = 0.9
        self._armed = False
        self._blocked_senders: set[str] = set()

        self._current_choices: list[str] = []
        self._choice_line_id: str = ""
        self._tool_win = None

        self.win = tk.Toplevel(self.root)
        self.win.title("Game Mode")
        self.win.geometry("820x620")

        top = ttk.Frame(self.win)
        top.pack(fill=tk.X, padx=10, pady=8)

        self.status_var = tk.StringVar(value="대기")
        ttk.Label(top, textvariable=self.status_var).pack(side=tk.LEFT)

        self.arm_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="ARM", variable=self.arm_var, command=self._on_arm_toggle).pack(side=tk.RIGHT)

        mid = ttk.Frame(self.win)
        mid.pack(fill=tk.BOTH, expand=True, padx=10, pady=8)

        self.log_area = tk.Text(mid, wrap="word")
        self.log_area.pack(fill=tk.BOTH, expand=True)
        self.log_area.configure(state="disabled")

        bottom = ttk.Frame(self.win)
        bottom.pack(fill=tk.X, padx=10, pady=8)

        ttk.Label(bottom, text="오너 명령").pack(side=tk.LEFT)
        self.cmd_var = tk.StringVar(value="")
        self.cmd_entry = ttk.Entry(bottom, textvariable=self.cmd_var)
        self.cmd_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        self.cmd_entry.bind("<Return>", lambda _e: self._run_cmd())
        ttk.Button(bottom, text="실행", command=self._run_cmd).pack(side=tk.LEFT)

        choice_box = ttk.Frame(self.win)
        choice_box.pack(fill=tk.X, padx=10, pady=(0, 10))
        ttk.Label(choice_box, text="선택지(관리자)").pack(side=tk.LEFT)
        ttk.Button(choice_box, text="툴/정보", command=self._open_tools).pack(side=tk.RIGHT)
        self.choice_btns: list[ttk.Button] = []
        for i in range(3):
            b = ttk.Button(choice_box, text="-", command=lambda k=i: self._pick_choice(k))
            b.pack(side=tk.LEFT, padx=4)
            b.state(["disabled"])
            self.choice_btns.append(b)

        self.win.protocol("WM_DELETE_WINDOW", self.close)

        if not (OPENAI_API_KEY or "").strip():
            self._set_status("OPENAI_API_KEY 없음: GPT 반응은 폴백만")
        else:
            self._set_status("실행 준비")

        self._start()

    def close(self):
        self._stop.set()
        try:
            if self._thread:
                self._thread.join(0.8)
        except Exception:
            pass
        self._thread = None
        try:
            self.win.destroy()
        except Exception:
            pass

    def _on_arm_toggle(self):
        self._armed = bool(self.arm_var.get())
        self._log(f"ARM={'ON' if self._armed else 'OFF'}")

    def _start(self):
        self._stop.clear()
        t = threading.Thread(target=self._loop, daemon=True)
        self._thread = t
        t.start()
        self.win.after(100, self._drain)

    def _read_offset(self) -> int:
        try:
            if self.offset_path.exists():
                raw = self.offset_path.read_text(encoding="utf-8").strip()
                return int(raw) if raw else 0
        except Exception:
            return 0
        return 0

    def _write_offset(self, off: int) -> None:
        try:
            self.offset_path.parent.mkdir(parents=True, exist_ok=True)
            self.offset_path.write_text(str(int(off)), encoding="utf-8")
        except Exception:
            pass

    def _loop(self):
        off = self._read_offset()
        while not self._stop.is_set():
            try:
                if not self.bridge_path.exists():
                    time.sleep(0.25)
                    continue
                with open(self.bridge_path, "r", encoding="utf-8", errors="ignore") as f:
                    try:
                        if off > 0:
                            f.seek(off)
                    except Exception:
                        off = 0
                        f.seek(0)

                    while not self._stop.is_set():
                        line = f.readline()
                        if not line:
                            break
                        off = f.tell()
                        obj = self._parse(line)
                        if obj is not None:
                            self._enqueue(obj)
                self._write_offset(off)
            except Exception:
                pass
            time.sleep(0.25)

    def _parse(self, line: str) -> dict | None:
        raw = (line or "").strip()
        if not raw.startswith("{"):
            return None
        try:
            obj = json.loads(raw)
        except Exception:
            return None
        return obj if isinstance(obj, dict) else None

    def _enqueue(self, obj: dict) -> None:
        with self._queue_lock:
            self._queue.append(obj)

    def _drain(self):
        try:
            batch: list[dict] = []
            with self._queue_lock:
                if self._queue:
                    batch = self._queue[:]
                    self._queue.clear()
            for obj in batch:
                self._handle(obj)
        finally:
            if not self._stop.is_set():
                self.win.after(120, self._drain)

    def _handle(self, obj: dict) -> None:
        t = str(obj.get("type") or "").strip()
        if t == "unity_dialogue":
            self._on_unity_dialogue(obj)
            return
        if t == "choice_present":
            self._on_choice_present(obj)
            return
        if t == "viewer_chat":
            self._on_viewer_chat(obj)
            return

    def _on_unity_dialogue(self, obj: dict) -> None:
        sk = str(obj.get("sceneKey") or "").strip() or self.state.scene_key
        st = str(obj.get("sceneTitle") or "").strip() or self.state.scene_title
        self.state.scene_key = sk
        self.state.scene_title = st

        sp = str(obj.get("speaker") or "").strip()
        tx = str(obj.get("text") or "").strip()
        self._log(f"[UNITY] ({st}) {sp}: {tx}")
        self._store_line(sk, sp, tx, kind="unity")

    def _on_viewer_chat(self, obj: dict) -> None:
        sender = str(obj.get("sender") or "").strip()
        text = str(obj.get("text") or "").strip()
        if not text:
            return
        if sender in self._blocked_senders:
            return

        now = time.time()
        if (now - float(self._last_luna_ts or 0.0)) < self._min_cooldown:
            return
        self._last_luna_ts = now

        reply = self._gen_luna_reply(sender=sender, text=text)
        if not reply:
            return

        self._emit_to_unity(
            {
                "type": "luna_react",
                "speaker": "루나",
                "sender": sender,
                "text": reply,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
        )
        self._log(f"[루나] {reply}")
        self._store_line(self.state.scene_key, "루나", reply, kind="ai")

    def _on_choice_present(self, obj: dict) -> None:
        self._choice_line_id = str(obj.get("lineId") or "").strip()
        cands = [str(obj.get("c1") or "").strip(), str(obj.get("c2") or "").strip(), str(obj.get("c3") or "").strip()]
        self._current_choices = [c for c in cands if c]
        self._log("[CHOICE] " + " / ".join(self._current_choices))
        for i, b in enumerate(self.choice_btns):
            if i < len(self._current_choices):
                b.configure(text=self._current_choices[i])
                b.state(["!disabled"])
            else:
                b.configure(text="-")
                b.state(["disabled"])

    def _pick_choice(self, idx: int) -> None:
        if not self._armed:
            self._log("ARM 필요")
            return
        if idx < 0 or idx >= len(self._current_choices):
            return
        self._emit_to_unity({"type": "choice_select", "text": str(idx), "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        for b in self.choice_btns:
            b.state(["disabled"])

    def _open_tools(self):
        try:
            if self._tool_win is not None:
                try:
                    self._tool_win.lift()
                    return
                except Exception:
                    self._tool_win = None

            w = tk.Toplevel(self.win)
            w.title("Game Mode - Tools")
            w.geometry("560x380")
            self._tool_win = w

            t = tk.Text(w, wrap="word")
            t.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

            info = []
            info.append(f"bridge: {self.bridge_path}")
            info.append(f"offset: {self.offset_path}")
            info.append(f"log: {self.log_dir}")
            info.append(f"model: {self.model_primary} (fallback {self.model_fallback})")
            info.append(f"scene: {self.state.scene_key} / {self.state.scene_title}")
            info.append(f"ARM: {'ON' if self._armed else 'OFF'}")
            info.append("commands: /help, /scene, /ban, /unban, /emit, /arm")
            t.insert("end", "\n".join(info))
            t.configure(state="disabled")

            w.protocol("WM_DELETE_WINDOW", lambda: (w.destroy(), setattr(self, "_tool_win", None)))
        except Exception:
            return

    def _gen_luna_reply(self, *, sender: str, text: str) -> str:
        scene = self.state.scene_title
        chat = f"[시청자]\n{sender}: {text}\n"

        used = self._said_set(self.state.scene_key, "루나")
        ban = "\n".join(list(sorted(list(used)))[-12:])
        system = (
            "너는 게임 진행자 AI '루나(변호사)'다.\n"
            "- 배경: 스토리 게임 진행 중. 씬 이름을 고려해.\n"
            "- 말투: 재치 있고 빠르며 짧다.\n"
            "- 출력: 한국어 1~2문장, 답변만.\n"
            "- 같은 문장을 반복 금지(아래 BAN과 동일한 문장 금지).\n"
            f"- 현재 씬: {scene}\n"
            "\n[BAN]\n"
            + ban
        )

        if not (OPENAI_API_KEY or "").strip():
            return "응. 일단 기록해둘게."

        out = self._ai.generate_reply(
            [{"role": "user", "content": chat}],
            system_prompt_override=system,
            model_override=self.model_primary,
            max_tokens=160,
            temperature=0.65,
        )
        out = (out or "").strip()
        if not out:
            return ""

        n = _norm(out)
        if n in used:
            out2 = self._ai.generate_reply(
                [{"role": "user", "content": chat}],
                system_prompt_override=system + "\n\n방금 답은 금지. 다른 표현으로 다시.\n",
                model_override=self.model_primary,
                max_tokens=160,
                temperature=0.8,
            )
            out2 = (out2 or "").strip()
            if out2 and _norm(out2) not in used:
                out = out2

        return out

    def _emit_to_unity(self, payload: dict) -> None:
        try:
            self.bridge_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.bridge_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def _store_line(self, scene_key: str, speaker: str, text: str, *, kind: str):
        sk = (scene_key or "unknown").strip() or "unknown"
        sp = (speaker or "unknown").strip() or "unknown"
        tx = (text or "").strip()
        if not tx:
            return
        self.log_dir.mkdir(parents=True, exist_ok=True)
        scene_dir = self.log_dir / sk
        scene_dir.mkdir(parents=True, exist_ok=True)
        p = scene_dir / f"{sp}.jsonl"
        try:
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, "speaker": sp, "text": tx}, ensure_ascii=False) + "\n")
        except Exception:
            pass

        self._said_set(sk, sp).add(_norm(tx))

    def _said_set(self, scene_key: str, speaker: str) -> set[str]:
        sk = (scene_key or "unknown").strip() or "unknown"
        sp = (speaker or "unknown").strip() or "unknown"
        if sk not in self._said_by_scene:
            self._said_by_scene[sk] = {}
        if sp not in self._said_by_scene[sk]:
            self._said_by_scene[sk][sp] = set()
        return self._said_by_scene[sk][sp]

    def _run_cmd(self):
        raw = (self.cmd_var.get() or "").strip()
        self.cmd_var.set("")
        if not raw:
            return

        if raw.startswith("/"):
            self._handle_command(raw)
            return

        self._log("/help")

    def _handle_command(self, cmd: str):
        parts = cmd.strip().split(" ")
        name = parts[0].lower()
        args = parts[1:]

        if name in ("/help", "/?"):
            self._log("/scene <key> <title>")
            self._log("/ban <sender>")
            self._log("/unban <sender>")
            self._log("/emit <speaker> <text>")
            self._log("/arm on|off")
            return

        if name == "/arm":
            if args and args[0].lower() in ("on", "1", "true"):
                self.arm_var.set(True)
            else:
                self.arm_var.set(False)
            self._on_arm_toggle()
            return

        if name == "/scene" and len(args) >= 2:
            self.state.scene_key = args[0].strip() or self.state.scene_key
            self.state.scene_title = " ".join(args[1:]).strip() or self.state.scene_title
            self._log(f"scene={self.state.scene_key} title={self.state.scene_title}")
            return

        if name == "/ban" and args:
            self._blocked_senders.add(args[0].strip())
            self._log("banned")
            return

        if name == "/unban" and args:
            self._blocked_senders.discard(args[0].strip())
            self._log("unbanned")
            return

        if name == "/emit" and len(args) >= 2:
            if not self._armed:
                self._log("ARM 필요")
                return
            speaker = args[0].strip()
            text = " ".join(args[1:]).strip()
            if speaker and text:
                self._emit_to_unity({"type": "luna_react", "speaker": speaker, "text": text, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
            return

        self._log("알 수 없는 명령")

    def _log(self, msg: str):
        self.log_area.configure(state="normal")
        self.log_area.insert("end", (msg or "") + "\n")
        self.log_area.see("end")
        self.log_area.configure(state="disabled")

    def _set_status(self, msg: str):
        self.status_var.set(msg)
