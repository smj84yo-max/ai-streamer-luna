"""
check_audio_routing.py
오버워치 팀보이스 오디오 라우팅 상태를 진단한다.

실행:  python Broadcast_Mode/Scripts/check_audio_routing.py
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from Common.audio_router import check_cable_routing, list_output_devices, find_sd_output_device_index

def main():
    print("=" * 60)
    print("오버워치 팀보이스 오디오 라우팅 진단")
    print("=" * 60)

    # 1. VB-Audio Cable 상태
    print("\n[1] VB-Audio Virtual Cable 감지")
    result = check_cable_routing()
    print(result["details"])

    # 2. 전체 출력 장치 목록
    print("\n[2] 출력 장치 목록 (TTS 송출 가능)")
    devs = list_output_devices()
    if devs:
        for d in devs:
            print(f"  [{d['index']:2d}] {d['name']}")
    else:
        print("  출력 장치 없음 (sounddevice 미설치?)")

    # 3. 입력 장치 목록 (STT/마이크용)
    print("\n[3] 입력 장치 목록 (마이크/STT용)")
    try:
        import sounddevice as sd
        devices = sd.query_devices()
        for idx, dev in enumerate(devices):
            if dev.get("max_input_channels", 0) > 0:
                print(f"  [{idx:2d}] {dev['name']}")
    except Exception as e:
        print(f"  오류: {e}")

    # 4. 권장 설정 안내
    print("\n[4] 권장 설정")
    print("""
  ┌─ Windows 오디오 설정 ────────────────────────────────────┐
  │                                                            │
  │  재생(출력) 장치:  헤드폰/스피커  (게임 사운드용)         │
  │  기본 통신 장치:   CABLE Output   (오버워치 팀보이스용)   │
  │  녹음(입력) 장치:  실제 헤드셋 마이크  (STT용)            │
  │                                                            │
  │  마이크 속성 → 청취 탭 → "이 장치로 듣기" = ✗ 해제       │
  │  (활성화 시 마이크 음성이 스피커로 나와 루프백 발생)       │
  │                                                            │
  └────────────────────────────────────────────────────────────┘

  ┌─ 오버워치 설정 ──────────────────────────────────────────┐
  │                                                            │
  │  사운드 → 음성채팅 → 입력 장치:                           │
  │    "CABLE Output(VB-Audio Virtual Cable)"  선택            │
  │  (이 장치로 TTS만 들어가고, 물리 마이크는 차단됨)         │
  │                                                            │
  │  마이크 음소거 ON (물리 마이크 이중 노출 방지)            │
  │                                                            │
  └────────────────────────────────────────────────────────────┘

  ┌─ ai_streamer (.env) ─────────────────────────────────────┐
  │                                                            │
  │  TEAM_VOICE_DEVICE_NAME=CABLE Input(VB-Audio Virtual Cable)│
  │  MONITOR_DEVICE_NAME=헤드폰 장치명  (위 [2] 목록에서 확인)│
  │    → 비워두면 팀보이스 모드에서 모니터링 자동 비활성화    │
  │      (루프백 방지 안전 모드)                               │
  │                                                            │
  └────────────────────────────────────────────────────────────┘
""")

    # 5. .env 현재 값 확인
    print("[5] 현재 .env 설정값")
    from Common.config import TEAM_VOICE_DEVICE_NAME, MONITOR_DEVICE_NAME, MODEL_NAME
    print(f"  TEAM_VOICE_DEVICE_NAME = {TEAM_VOICE_DEVICE_NAME!r}")
    print(f"  MONITOR_DEVICE_NAME    = {MONITOR_DEVICE_NAME!r}")
    print(f"  MODEL_NAME             = {MODEL_NAME!r}")

    team_idx = find_sd_output_device_index(TEAM_VOICE_DEVICE_NAME)
    if team_idx is not None:
        print(f"  → 팀보이스 장치 인덱스: {team_idx} ✓")
    else:
        print(f"  → 팀보이스 장치 미발견 ✗  (장치명 확인 필요)")

    if MONITOR_DEVICE_NAME:
        mon_idx = find_sd_output_device_index(MONITOR_DEVICE_NAME)
        if mon_idx is not None:
            print(f"  → 모니터 장치 인덱스:   {mon_idx} ✓")
        else:
            print(f"  → 모니터 장치 미발견 ✗  (장치명 확인 필요)")
    else:
        print("  → 모니터 장치 미설정 (팀보이스 모드에서 모니터링 없음 — 안전 모드)")

if __name__ == "__main__":
    main()
