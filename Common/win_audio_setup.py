"""
win_audio_setup.py
오버워치 팀보이스를 위한 Windows 오디오 자동 설정

기능:
  1. CABLE Output을 Windows 기본 통신 녹음 장치로 설정
     → 오버워치가 이 장치를 팀보이스 마이크로 자동 사용
  2. 물리 마이크의 '이 장치로 듣기(Listen to this device)' 비활성화
     → 마이크 소리가 스피커로 나와 루프백되는 현상 차단

사용:
  from Common.win_audio_setup import auto_configure_overwatch
  ok, messages = auto_configure_overwatch()
"""
from __future__ import annotations

import subprocess
import winreg
from typing import Optional

# ── Registry constants ──────────────────────────────────────────────────────
_MMD_CAPTURE = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Capture"
_LISTEN_KEY   = "{24DBB0FC-9311-4B3D-9CF0-18FF155639D4},1"
_NAME_KEY     = "{a45c254e-df1c-4efd-8020-67d146a850e0},14"
# PROPVARIANT: VT_BOOL(0x000B) + padding + VARIANT_FALSE(0x0000)
_PROPVAR_FALSE = bytes([0x0B,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
                        0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00])


def _enum_capture_devices() -> list[tuple[str, str]]:
    """(GUID, friendly_name) 목록 — 오디오 캡처(마이크) 장치 전체"""
    results: list[tuple[str, str]] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _MMD_CAPTURE) as root:
            i = 0
            while True:
                try:
                    guid = winreg.EnumKey(root, i); i += 1
                except OSError:
                    break
                try:
                    props_path = f"{_MMD_CAPTURE}\\{guid}\\Properties"
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, props_path) as pk:
                        name, _ = winreg.QueryValueEx(pk, _NAME_KEY)
                        results.append((guid, str(name)))
                except OSError:
                    results.append((guid, guid))
    except Exception:
        pass
    return results


def _disable_listen(guid: str) -> bool:
    """지정 장치의 '이 장치로 듣기'를 비활성화"""
    try:
        props_path = f"{_MMD_CAPTURE}\\{guid}\\Properties"
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, props_path, 0,
            winreg.KEY_ALL_ACCESS
        ) as k:
            winreg.SetValueEx(k, _LISTEN_KEY, 0, winreg.REG_BINARY, _PROPVAR_FALSE)
        return True
    except PermissionError:
        return False  # 관리자 권한 필요
    except Exception:
        return False


def _get_device_id_for_name(name_hint: str) -> Optional[str]:
    """
    sounddevice로 캡처 장치 이름을 찾은 뒤,
    레지스트리에서 해당 friendly_name 을 가진 GUID를 반환한다.
    """
    hint = (name_hint or "").lower().strip()
    for guid, fname in _enum_capture_devices():
        if hint in fname.lower():
            return guid
    return None


def _get_endpoint_id_for_guid(guid: str) -> Optional[str]:
    """레지스트리에서 Windows 오디오 엔드포인트 ID 문자열을 읽는다."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             f"{_MMD_CAPTURE}\\{guid}") as k:
            # 일부 버전은 EndpointId 라는 별도 값이 없고 guid 자체가 ID
            # 기기 ID 형식: {0.0.1.00000000}.{GUID}
            try:
                val, _ = winreg.QueryValueEx(k, "DeviceId")
                return str(val)
            except OSError:
                pass
    except Exception:
        pass
    # Fallback: construct from GUID
    return f"{{0.0.1.00000000}}.{guid}"


def _set_comm_device_ps(device_id: str) -> tuple[bool, str]:
    """
    PowerShell + 인라인 C# 으로 Windows 기본 '통신' 녹음 장치를 설정한다.
    (eCommunications role = 2)
    """
    # IPolicyConfig vtable — undocumented but stable Vista ~ Win11
    cs = r"""
using System;
using System.Runtime.InteropServices;
[ComImport, Guid("F8679F50-850A-41CF-9C72-430F290290C8"),
 InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IPolicyConfig {
    void a(); void b(); void c(); void d(); void e();
    void f(); void g(); void h(); void i(); void j();
    [PreserveSig]
    int SetDefaultEndpoint(
        [MarshalAs(UnmanagedType.LPWStr)] string pwstrDeviceId,
        uint role);
    void k();
}
[ComImport, Guid("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9")]
public class CPolicyConfigClient {}
public static class AudioDefaultSetter {
    // PowerShell 5.1 의 '-as [IPolicyConfig]' 캐스팅은 null 이 되므로 C# 안에서 캐스팅한다.
    public static int Set(string id, uint role) {
        var c = (IPolicyConfig)new CPolicyConfigClient();
        return c.SetDefaultEndpoint(id, role);
    }
}
"""
    # device_id safe for PS string interpolation
    safe_id = device_id.replace('"', '').replace("'", "")
    script = f"""
Add-Type -TypeDefinition @'
{cs}
'@ -ErrorAction Stop
$hr = [AudioDefaultSetter]::Set("{safe_id}", 2)
if ($hr -eq 0) {{ Write-Output "OK" }} else {{ Write-Output "HR=$hr" }}
"""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20
        )
        out = (r.stdout + r.stderr).strip()
        return ("OK" in out), out
    except Exception as e:
        return False, str(e)


def disable_mic_listen_all(skip_hint: str = "cable") -> tuple[int, int, list[str]]:
    """
    모든 마이크에서 '이 장치로 듣기'를 비활성화한다.
    skip_hint 이름을 포함하는 장치(CABLE 등)는 건너뛴다.
    Returns: (성공 수, 실패 수, 메시지 목록)
    """
    ok = fail = 0
    msgs: list[str] = []
    for guid, name in _enum_capture_devices():
        if skip_hint and skip_hint.lower() in name.lower():
            msgs.append(f"  스킵: {name} (가상 케이블)")
            continue
        if _disable_listen(guid):
            ok += 1
            msgs.append(f"  ✓ {name}: 이 장치로 듣기 비활성화")
        else:
            fail += 1
            msgs.append(f"  ✗ {name}: 권한 부족 (관리자 권한 필요)")
    return ok, fail, msgs


def set_cable_as_comm_mic() -> tuple[bool, str]:
    """
    'CABLE Output'을 Windows 기본 통신 녹음 장치로 설정한다.
    오버워치는 Windows 기본 통신 장치를 팀보이스 마이크로 사용하므로
    이 설정 하나로 오버워치 내 별도 설정 없이 CABLE Output이 팀보이스 입력이 된다.
    """
    # 1. 장치 목록에서 CABLE Output GUID 찾기
    cable_guid: Optional[str] = None
    cable_name: str = ""
    for guid, name in _enum_capture_devices():
        if "cable output" in name.lower():
            cable_guid = guid
            cable_name = name
            break

    if cable_guid is None:
        return False, "CABLE Output 장치를 찾을 수 없습니다. VB-Audio Virtual Cable이 설치되어 있는지 확인하세요."

    # 2. 엔드포인트 ID 구성
    ep_id = _get_endpoint_id_for_guid(cable_guid)
    if ep_id is None:
        return False, f"엔드포인트 ID 조회 실패: {cable_guid}"

    # 3. PowerShell로 기본 통신 장치 설정
    ok, detail = _set_comm_device_ps(ep_id)
    if ok:
        return True, f"✓ '{cable_name}'을 기본 통신 마이크로 설정 완료"
    else:
        # Fallback: try with shorter GUID format
        ok2, detail2 = _set_comm_device_ps(f"{{0.0.1.00000000}}.{cable_guid}")
        if ok2:
            return True, f"✓ '{cable_name}'을 기본 통신 마이크로 설정 완료"
        return False, f"기본 통신 장치 설정 실패: {detail}\n{detail2}"


def get_current_comm_mic_id() -> Optional[str]:
    """
    현재 Windows 기본 '통신' 녹음 장치의 ID 문자열을 반환한다.
    나중에 restore_comm_mic()로 복원할 때 사용한다. 실패 시 None.
    """
    cs = r"""
using System;
using System.Runtime.InteropServices;

[ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"),
 InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDeviceEnumerator {
    void EnumAudioEndpoints(int dataFlow, int stateMask,
        [MarshalAs(UnmanagedType.Interface)] out object ppDevices);
    [PreserveSig]
    int GetDefaultAudioEndpoint(int dataFlow, int role,
        [MarshalAs(UnmanagedType.Interface)] out IMMDevice ppDevice);
    void GetDevice([MarshalAs(UnmanagedType.LPWStr)] string pwstrId,
        [MarshalAs(UnmanagedType.Interface)] out IMMDevice ppDevice);
    void RegisterEndpointNotificationCallback(IntPtr pClient);
    void UnregisterEndpointNotificationCallback(IntPtr pClient);
}
[ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"),
 InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDevice {
    [PreserveSig] int Activate(ref Guid iid, int ctx, IntPtr p, out IntPtr pp);
    [PreserveSig] int OpenPropertyStore(int acc, out IntPtr pp);
    [PreserveSig] int GetId([MarshalAs(UnmanagedType.LPWStr)] out string id);
    [PreserveSig] int GetState(out int s);
}
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E"),
 ClassInterface(ClassInterfaceType.None)]
public class MMDeviceEnumerator {}
"""
    script = f"""
Add-Type -TypeDefinition @'
{cs}
'@ -ErrorAction Stop
try {{
    $en = New-Object MMDeviceEnumerator
    $enum = $en -as [IMMDeviceEnumerator]
    $dev = $null
    $hr = $enum.GetDefaultAudioEndpoint(1, 2, [ref]$dev)
    if ($hr -eq 0 -and $dev -ne $null) {{
        $id = ""
        $null = $dev.GetId([ref]$id)
        Write-Output $id
    }} else {{ Write-Output "" }}
}} catch {{ Write-Output "" }}
"""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
        )
        result = r.stdout.strip()
        return result if result else None
    except Exception:
        return None


def restore_comm_mic(device_id: str) -> tuple[bool, str]:
    """
    get_current_comm_mic_id()로 저장해둔 장치 ID로 기본 통신 마이크를 복원한다.
    """
    if not device_id:
        return False, "복원할 장치 ID가 없습니다."
    ok, detail = _set_comm_device_ps(device_id)
    if ok:
        return True, f"✓ 기본 통신 마이크 복원 완료"
    return False, f"복원 실패: {detail}"


def auto_configure_overwatch() -> tuple[bool, list[str]]:
    """
    오버워치 팀보이스를 위한 Windows 오디오 자동 설정을 모두 실행한다.

    Returns
    -------
    (전체_성공, 메시지_목록)
    """
    msgs: list[str] = []
    overall_ok = True

    msgs.append("=== Windows 오디오 자동 설정 시작 ===")

    # Step 1: CABLE Output → 기본 통신 마이크
    msgs.append("\n[1] CABLE Output → Windows 기본 통신 마이크 설정")
    ok1, msg1 = set_cable_as_comm_mic()
    msgs.append(f"  {msg1}")
    if not ok1:
        overall_ok = False

    # Step 2: 물리 마이크 '이 장치로 듣기' 비활성화
    msgs.append("\n[2] 물리 마이크 '이 장치로 듣기' 비활성화")
    ok_cnt, fail_cnt, sub_msgs = disable_mic_listen_all(skip_hint="cable")
    msgs.extend(sub_msgs)
    if fail_cnt > 0:
        msgs.append(f"  → {fail_cnt}개 실패 (관리자 권한으로 실행 필요)")
        overall_ok = False
    if ok_cnt > 0:
        msgs.append(f"  → {ok_cnt}개 성공")

    # Step 3: 결과 안내
    msgs.append("\n[결과 안내]")
    if overall_ok:
        msgs.append("  모든 설정이 완료되었습니다.")
        msgs.append("  오버워치는 재시작 없이 바로 CABLE Output을 팀보이스 마이크로 사용합니다.")
        msgs.append("  (오버워치 음성채팅 입력 장치: 기본 통신 장치)")
    else:
        msgs.append("  일부 설정에 실패했습니다. 아래 수동 방법을 참고하세요:")
        msgs.append("  - 관리자 권한으로 이 프로그램을 재실행하거나")
        msgs.append("  - 오버워치 설정 → 사운드 → 음성채팅 입력: CABLE Output 직접 선택")

    msgs.append("\n=== 설정 완료 ===")
    return overall_ok, msgs
