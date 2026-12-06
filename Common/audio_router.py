"""
audio_router.py
오디오를 특정 장치로 독립 라우팅하는 유틸리티.

오버워치 팀보이스 문제 해결 구조:
  TTS ──► CABLE Input  (sounddevice 장치 인덱스 지정)
                │
           CABLE Output ──► 오버워치 팀보이스 마이크 입력
                               (오버워치 설정에서 CABLE Output 선택)

  TTS ──► Monitor 장치 (헤드폰, 별도 스트림)  ← 사용자 청취용

물리 마이크는 STT 전용으로만 연결되며, CABLE에 절대 혼입되지 않는다.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional


def find_sd_output_device_index(name_hint: str) -> Optional[int]:
    """sounddevice 출력 장치 인덱스를 이름(부분일치, 대소문자 무시)으로 찾는다.

    PortAudio(sounddevice)는 장치명을 31자로 잘라 저장한다.
    pygame/SDL2 이름(full)과 sounddevice 이름(truncated)이 달라도 찾을 수 있도록
    양방향 포함 검사를 사용한다.
    """
    try:
        import sounddevice as sd
        name_lower = (name_hint or "").lower().strip()
        if not name_lower:
            return None
        devices = sd.query_devices()
        for idx, dev in enumerate(devices):
            if dev.get("max_output_channels", 0) > 0:
                dev_lower = dev.get("name", "").lower()
                # 양방향 포함 검사: hint ⊂ dev_name OR dev_name ⊂ hint
                if name_lower in dev_lower or dev_lower in name_lower:
                    return idx
    except Exception:
        pass
    return None


def list_output_devices() -> list[dict]:
    """현재 시스템의 오디오 출력 장치 목록을 반환한다."""
    try:
        import sounddevice as sd
        devices = sd.query_devices()
        return [
            {"index": idx, "name": dev["name"], "channels": dev["max_output_channels"]}
            for idx, dev in enumerate(devices)
            if dev.get("max_output_channels", 0) > 0
        ]
    except Exception:
        return []


def _stream_to_device(data, samplerate: int, device_idx: int, done_event: threading.Event):
    """지정 장치로 오디오를 스트림 재생하고, 완료 시 done_event를 set한다."""
    try:
        import sounddevice as sd
        channels = data.shape[1] if data.ndim > 1 else 1
        with sd.OutputStream(samplerate=samplerate, channels=channels, device=device_idx) as stream:
            chunk_size = 2048
            for i in range(0, len(data), chunk_size):
                stream.write(data[i : i + chunk_size])
    except Exception as e:
        print(f"[AudioRouter] 장치 {device_idx} 재생 오류: {e}")
    finally:
        done_event.set()


def play_dual(
    audio_path: str | Path,
    team_device_name: str,
    monitor_device_name: str = "",
    monitor_enabled: bool = False,
    blocking: bool = True,
) -> None:
    """
    TTS 오디오를 팀보이스 장치와 모니터 장치에 독립적으로 동시 재생한다.

    Parameters
    ----------
    audio_path       : 재생할 오디오 파일 경로
    team_device_name : 팀보이스 장치 이름 (예: "CABLE Input")
    monitor_device_name : 모니터링 장치 이름 (예: 헤드폰 장치명). 비어있으면 모니터링 없음.
    monitor_enabled  : True 여야 모니터링 재생을 시도한다
    blocking         : True이면 재생 완료까지 블록

    팀 장치와 모니터 장치가 같으면 한 번만 재생한다.
    """
    try:
        import soundfile as sf
        import numpy as np

        data, fs = sf.read(str(audio_path), dtype="float32")
        if data.ndim == 1:
            data = data.reshape(-1, 1)
    except Exception as e:
        print(f"[AudioRouter] 파일 읽기 실패: {e}")
        return

    team_idx = find_sd_output_device_index(team_device_name)
    monitor_idx = (
        find_sd_output_device_index(monitor_device_name)
        if monitor_enabled and monitor_device_name
        else None
    )

    events: list[threading.Event] = []
    threads: list[threading.Thread] = []

    def launch(idx: int):
        ev = threading.Event()
        events.append(ev)
        t = threading.Thread(
            target=_stream_to_device,
            args=(data.copy(), fs, idx, ev),
            daemon=True,
        )
        t.start()
        threads.append(t)

    if team_idx is not None:
        launch(team_idx)
    else:
        print(f"[AudioRouter] 팀 장치 '{team_device_name}' 미발견, 기본 장치로 폴백")
        try:
            import sounddevice as sd
            sd.play(data, fs, blocking=False)
        except Exception:
            pass

    if monitor_idx is not None and monitor_idx != team_idx:
        launch(monitor_idx)

    if blocking:
        for ev in events:
            ev.wait()


def check_cable_routing() -> dict:
    """
    VB-Audio CABLE 라우팅 상태를 간단히 진단한다.
    Returns: {"cable_input_found": bool, "cable_output_found": bool, "details": str}
    """
    try:
        import sounddevice as sd
        devices = sd.query_devices()
        has_input = any(
            "cable input" in d.get("name", "").lower()
            for d in devices
            if d.get("max_output_channels", 0) > 0
        )
        has_output = any(
            "cable output" in d.get("name", "").lower()
            for d in devices
            if d.get("max_input_channels", 0) > 0
        )
        details = []
        if has_input:
            details.append("CABLE Input(출력 장치) ✓")
        else:
            details.append("CABLE Input(출력 장치) ✗ — VB-Audio Cable 미설치 또는 미감지")
        if has_output:
            details.append("CABLE Output(입력 장치) ✓")
        else:
            details.append("CABLE Output(입력 장치) ✗ — 오버워치 마이크 입력으로 사용 불가")
        if has_input and not has_output:
            details.append("⚠ CABLE Output이 없으면 오버워치 팀보이스 입력으로 선택 불가능.")
            details.append("  해결: 오버워치 팀보이스 설정 → 마이크 입력 = 'CABLE Output(VB-Audio Virtual Cable)'")
        return {
            "cable_input_found": has_input,
            "cable_output_found": has_output,
            "details": "\n".join(details),
        }
    except Exception as e:
        return {"cable_input_found": False, "cable_output_found": False, "details": str(e)}
