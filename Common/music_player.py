from __future__ import annotations

import os
import random
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import sounddevice as sd


@dataclass
class MusicState:
    base_volume: float = 0.5
    duck: bool = False
    mute: bool = False
    video_mute: bool = False

    def effective_volume(self) -> float:
        if self.mute or self.video_mute:
            return 0.0
        if self.duck:
            return max(0.0, min(1.0, self.base_volume * 0.1))
        return max(0.0, min(1.0, self.base_volume))


class FFmpegMusicPlayer:
    def __init__(self, *, media_dir: str, base_volume: float = 0.5, sample_rate: int = 48000):
        self.media_dir = Path(media_dir)
        self.sample_rate = int(sample_rate)
        self.state = MusicState(base_volume=float(base_volume))

        self._playlist_lock = threading.Lock()
        self._playlist: list[Path] = []
        self._playlist_file: Optional[Path] = None
        self.current_track: Optional[Path] = None

        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None
        self._stream: Optional[sd.OutputStream] = None
        self._buf = bytearray()
        self._buf_lock = threading.Lock()
        self._reader_stop = threading.Event()
        self._reader_thread: Optional[threading.Thread] = None
        self._eof = False

        self._recent: list[str] = []
        self._recent_max = 8

        self.on_log = None
        self.on_track = None

    def _log(self, msg: str) -> None:
        try:
            if callable(self.on_log):
                self.on_log(msg)
        except Exception:
            pass

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._reader_stop.set()
        self._kill_proc()
        self._close_stream()

    def next_track(self) -> None:
        self._reader_stop.set()
        self._kill_proc()
        self._close_stream()

    def set_media_dir(self, path: str) -> None:
        p = Path(path)
        self.media_dir = p

    def clear_playlist(self) -> None:
        with self._playlist_lock:
            self._playlist = []
            self._playlist_file = None

    def set_playlist(self, paths: list[str]) -> int:
        items: list[Path] = []
        for s in paths or []:
            try:
                p = Path(s)
            except Exception:
                continue
            if p.exists() and p.is_file():
                items.append(p)
        with self._playlist_lock:
            self._playlist = items
            self._playlist_file = None
        return len(items)

    def load_playlist_file(self, playlist_path: str) -> int:
        p = Path(playlist_path)
        if not p.exists() or not p.is_file():
            raise FileNotFoundError(str(p))

        media_exts = {".mp4", ".m4a", ".mp3", ".wav", ".ogg"}
        if p.suffix.lower() in media_exts:
            with self._playlist_lock:
                self._playlist = [p]
                self._playlist_file = p
            return 1

        if p.suffix.lower() not in {".m3u", ".m3u8", ".txt"}:
            raise ValueError("플레이리스트 파일은 .m3u/.m3u8/.txt만 지원합니다")

        raw = p.read_bytes()
        try:
            txt = raw.decode("utf-8-sig")
        except Exception:
            txt = raw.decode("cp949", errors="ignore")
        lines = txt.splitlines()
        base = p.parent
        items: list[Path] = []
        for line in lines:
            t = (line or "").strip()
            if not t or t.startswith("#"):
                continue
            if "\x00" in t:
                continue
            try:
                pp = Path(t)
                if not pp.is_absolute():
                    pp = base / pp
            except Exception:
                continue
            try:
                if pp.exists() and pp.is_file():
                    items.append(pp)
            except Exception:
                continue

        with self._playlist_lock:
            self._playlist = items
            self._playlist_file = p
        return len(items)

    def set_base_volume(self, v01: float) -> None:
        self.state.base_volume = max(0.0, min(1.0, float(v01)))

    def set_duck(self, enabled: bool) -> None:
        self.state.duck = bool(enabled)

    def set_mute(self, enabled: bool) -> None:
        self.state.mute = bool(enabled)

    def set_video_mute(self, enabled: bool) -> None:
        self.state.video_mute = bool(enabled)

    def current_base_percent(self) -> int:
        return int(round(self.state.base_volume * 100))

    def _kill_proc(self) -> None:
        p = self._proc
        self._proc = None
        if not p:
            return
        try:
            p.kill()
        except Exception:
            pass

    def _close_stream(self) -> None:
        s = self._stream
        self._stream = None
        if not s:
            return
        try:
            s.stop()
        except Exception:
            pass
        try:
            s.close()
        except Exception:
            pass

    def _list_tracks(self) -> list[Path]:
        with self._playlist_lock:
            pl = list(self._playlist)
        if pl:
            return [p for p in pl if p.exists() and p.is_file()]
        if not self.media_dir.exists():
            return []
        exts = {".mp4", ".m4a", ".mp3", ".wav", ".ogg"}
        files: list[Path] = []
        try:
            for p in self.media_dir.rglob("*"):
                if p.is_file() and p.suffix.lower() in exts:
                    files.append(p)
        except Exception:
            return []
        return files

    def _pick_track(self, tracks: list[Path]) -> Optional[Path]:
        if not tracks:
            return None
        pool = [p for p in tracks if str(p) not in self._recent]
        if not pool:
            pool = tracks
        pick = random.choice(pool)
        s = str(pick)
        self._recent.append(s)
        if len(self._recent) > self._recent_max:
            self._recent = self._recent[-self._recent_max :]
        return pick

    def _ensure_ffmpeg(self) -> Optional[str]:
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
        exe2 = shutil.which("ffmpeg.exe")
        if exe2:
            return exe2
        return None

    def _start_track(self, path: Path) -> bool:
        ffmpeg = self._ensure_ffmpeg()
        if not ffmpeg:
            self._log("[Music] ffmpeg를 찾지 못했습니다. PATH에 ffmpeg를 추가하세요.")
            return False

        self._reader_stop.clear()
        self._eof = False
        with self._buf_lock:
            self._buf.clear()

        args = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(path),
            "-f",
            "f32le",
            "-ac",
            "2",
            "-ar",
            str(self.sample_rate),
            "-",
        ]
        try:
            self._proc = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except Exception as e:
            self._log(f"[Music] ffmpeg 실행 실패: {e}")
            self._proc = None
            return False

        def reader():
            p = self._proc
            if not p or not p.stdout:
                return
            try:
                while not self._reader_stop.is_set() and not self._stop.is_set():
                    chunk = p.stdout.read(65536)
                    if not chunk:
                        self._eof = True
                        break
                    with self._buf_lock:
                        self._buf.extend(chunk)
            except Exception:
                self._eof = True
                pass

        self._reader_thread = threading.Thread(target=reader, daemon=True)
        self._reader_thread.start()

        def callback(outdata, frames, time_info, status):
            needed = frames * 2 * 4
            raw = None
            with self._buf_lock:
                if len(self._buf) >= needed:
                    raw = bytes(self._buf[:needed])
                    del self._buf[:needed]
                else:
                    if len(self._buf) > 0 and self._eof:
                        raw = bytes(self._buf)
                        self._buf.clear()
                    else:
                        raw = None

            if raw is None:
                outdata[:] = 0
                return
            if len(raw) < needed:
                raw = raw + (b"\x00" * (needed - len(raw)))
            a = np.frombuffer(raw, dtype=np.float32).reshape(frames, 2)
            vol = self.state.effective_volume()
            if vol != 1.0:
                a = a * np.float32(vol)
            outdata[:] = a

        try:
            self._stream = sd.OutputStream(
                samplerate=self.sample_rate,
                channels=2,
                dtype="float32",
                callback=callback,
                blocksize=0,
            )
            self._stream.start()
        except Exception as e:
            self._log(f"[Music] 오디오 출력 실패: {e}")
            self._kill_proc()
            self._close_stream()
            return False

        self._log(f"[Music] 재생: {path.name}")
        self.current_track = path
        try:
            if callable(self.on_track):
                self.on_track(path)
        except Exception:
            pass
        return True

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                tracks = self._list_tracks()
                if not tracks:
                    self._log(f"[Music] 파일 없음: {self.media_dir}")
                    time.sleep(3.0)
                    continue

                pick = self._pick_track(tracks)
                if not pick:
                    time.sleep(1.0)
                    continue

                ok = self._start_track(pick)
                if not ok:
                    time.sleep(2.0)
                    continue

                while not self._stop.is_set():
                    p = self._proc
                    if not p:
                        break
                    if p.poll() is not None:
                        with self._buf_lock:
                            empty = len(self._buf) == 0
                        if empty:
                            break
                    time.sleep(0.25)

                self._reader_stop.set()
                self._kill_proc()
                self._close_stream()
                time.sleep(0.3)
            except Exception as e:
                self._log(f"[Music] 재생 루프 오류: {e}")
                try:
                    self._reader_stop.set()
                    self._kill_proc()
                    self._close_stream()
                except Exception:
                    pass
                time.sleep(1.0)
