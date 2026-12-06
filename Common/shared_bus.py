from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Optional


@dataclass(frozen=True)
class BusConfig:
    bus_path: Path
    state_path: Path
    app_id: str


def default_bus_path() -> Path:
    _project_root = Path(__file__).resolve().parent.parent
    return Path(os.getenv("DEBATE_BUS_PATH") or str(_project_root / "debate_bus.jsonl"))


def load_bus_config(app_id: str) -> BusConfig:
    _project_root = Path(__file__).resolve().parent.parent
    bus_path = default_bus_path()
    state_dir = Path(os.getenv("DEBATE_BUS_STATE_DIR") or str(_project_root / "state"))
    state_path = state_dir / f"{app_id}.offset"
    return BusConfig(bus_path=bus_path, state_path=state_path, app_id=app_id)


def _ensure_parent(p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)


def _lock_file(f) -> None:
    try:
        import msvcrt

        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        return
    except Exception:
        pass

    try:
        import fcntl

        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
    except Exception:
        return


def _unlock_file(f) -> None:
    try:
        import msvcrt

        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        return
    except Exception:
        pass

    try:
        import fcntl

        fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except Exception:
        return


def publish_event(
    cfg: BusConfig,
    *,
    event_type: str,
    text: str,
    source: str,
    meta: Optional[Dict[str, Any]] = None,
) -> None:
    _ensure_parent(cfg.bus_path)
    payload: Dict[str, Any] = {
        "ts": time.time(),
        "type": event_type,
        "source": source,
        "text": text,
        "meta": meta or {},
    }
    line = json.dumps(payload, ensure_ascii=False) + "\n"

    with open(cfg.bus_path, "a+", encoding="utf-8") as f:
        _lock_file(f)
        try:
            f.seek(0, os.SEEK_END)
            f.write(line)
            f.flush()
        finally:
            _unlock_file(f)


def _read_offset(cfg: BusConfig) -> int:
    try:
        if cfg.state_path.exists():
            raw = cfg.state_path.read_text(encoding="utf-8").strip()
            return int(raw) if raw else 0
    except Exception:
        return 0
    return 0


def _write_offset(cfg: BusConfig, off: int) -> None:
    _ensure_parent(cfg.state_path)
    cfg.state_path.write_text(str(int(off)), encoding="utf-8")


def tail_events(cfg: BusConfig) -> Iterable[Dict[str, Any]]:
    if not cfg.bus_path.exists():
        return []

    start = _read_offset(cfg)
    out = []
    with open(cfg.bus_path, "r", encoding="utf-8", errors="ignore") as f:
        f.seek(start)
        while True:
            line = f.readline()
            if not line:
                break
            try:
                out.append(json.loads(line))
            except Exception:
                continue
        end = f.tell()

    _write_offset(cfg, end)
    return out

