# -*- coding: utf-8 -*-
"""사용자 원본 음성에서 감정·억양(Prosody) 특징을 추출해 TTS 메타데이터를 만드는 모듈.

파이프라인:
    마이크 오디오(int16 numpy)
        → analyze_voice_emotion()   : 음향 특징 추출 + 감정/스타일 분류
        → finalize_with_text()      : STT 텍스트로 말속도(speed) 보정
        → typecast_params() 등      : TTS 엔진별 파라미터로 변환

감정 판단은 문장부호가 아니라 원본 음성의 음향 특징(RMS 에너지, F0 음정,
음정 방향, 떨림, 쉼 비율, 유성음 비율)만 사용한다.
감정이 명확하지 않으면 반드시 "neutral"을 반환한다.
"""
import json
import math
import os
import time

import numpy as np

try:
    import librosa
except Exception:
    librosa = None

# 화자 기준값(평소 음정·음량) 저장 위치 — 재시작해도 유지
_BASELINE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "voice_baseline.json"
)
_baseline = None  # {"pitch": float|None, "rms": float|None, "count": int}

# 일반 대화 기준치 — 말한 구간만 잰 RMS 기준 (무음 포함 전체 평균이던 0.12보다 높음)
_RMS_NORMAL = 0.15
# 한국어 평균 말속도 (음절/초) — speed 배율 계산 기준
_SYL_PER_SEC_NORMAL = 4.3


# ──────────────────────────────────────────────────────────
# 화자 기준값 (baseline)
# ──────────────────────────────────────────────────────────

def _load_baseline() -> dict:
    global _baseline
    if _baseline is not None:
        return _baseline
    _baseline = {"pitch": None, "rms": None, "count": 0}
    try:
        with open(_BASELINE_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            _baseline.update({k: d.get(k) for k in ("pitch", "rms", "count") if k in d})
    except Exception:
        pass
    return _baseline


def _update_baseline(pitch_mean, rms, energy_level):
    """평범하게 말한 발화(에너지 0.5~1.5)만 기준값에 반영한다.
    소리치거나 속삭인 발화가 기준을 오염시키지 않도록 하기 위함."""
    if not (0.5 < energy_level < 1.5):
        return
    b = _load_baseline()
    alpha = 0.15
    try:
        if pitch_mean:
            b["pitch"] = pitch_mean if not b.get("pitch") else (1 - alpha) * b["pitch"] + alpha * pitch_mean
        if rms:
            b["rms"] = rms if not b.get("rms") else (1 - alpha) * b["rms"] + alpha * rms
        b["count"] = int(b.get("count") or 0) + 1
        os.makedirs(os.path.dirname(_BASELINE_PATH), exist_ok=True)
        with open(_BASELINE_PATH, "w", encoding="utf-8") as f:
            json.dump(b, f)
    except Exception:
        pass


# ──────────────────────────────────────────────────────────
# 음향 특징 추출 + 감정 분류
# ──────────────────────────────────────────────────────────

def analyze_voice_emotion(arr: np.ndarray, sample_rate: int = 16000) -> dict:
    """마이크 오디오에서 감정/억양 메타데이터를 추출한다.

    반환 dict (실패 시 {}):
      emotion       str    angry/happy/sad/surprised/neutral
      style         str    shouting/whisper/tearful/soft/exclaim/normal
      pitch         float  평소 대비 음높이 배율 (기준값 없으면 1.0)
      speed         float  말속도 배율 (finalize_with_text로 보정됨)
      energy        float  0.0~2.0 (1.0 = 보통 발화)
      volume        float  0.0~1.0 절대 음량
      pause         str    short/medium/long
      intonation    str    rising/falling/flat
      stability     str    stable/normal/shaky (shaky = 목소리 떨림)
      + 원시 특징(pitch_mean, pitch_std, voiced_ratio, duration, …)
      + 하위호환 키(energy_level, pitch_trend)
    """
    try:
        y = arr.flatten().astype(np.float32) / 32768.0
        n = len(y)
        duration = n / float(sample_rate)
        if duration < 0.3:
            return {}

        # ── ① 프레임 단위 에너지 → 말한 구간/쉼(pause) 분석 ──
        frame_len = int(sample_rate * 0.03)
        hop = int(sample_rate * 0.01)
        n_frames = max(1, 1 + (n - frame_len) // hop)
        frame_rms = np.array([
            float(np.sqrt(np.mean(y[i * hop:i * hop + frame_len] ** 2)))
            for i in range(n_frames)
        ])
        thr = max(0.008, float(frame_rms.max()) * 0.08)
        speech_mask = frame_rms > thr
        # 발화 내부의 무음 구간(양끝 제외)
        idx = np.where(speech_mask)[0]
        pause_ratio = 0.0
        longest_pause = 0.0
        speech_span = duration
        if len(idx) >= 2:
            inner = speech_mask[idx[0]:idx[-1] + 1]
            silent = ~inner
            pause_ratio = float(silent.mean())
            run = best = 0
            for s in silent:
                run = run + 1 if s else 0
                best = max(best, run)
            longest_pause = best * 0.01  # hop 10ms
            speech_span = len(inner) * 0.01  # 실제 발화 구간(앞뒤 무음 제외)
        if longest_pause > 0.6 or pause_ratio > 0.35:
            pause = "long"
        elif longest_pause > 0.3 or pause_ratio > 0.2:
            pause = "medium"
        else:
            pause = "short"
        speech_time = max(0.2, speech_span * (1.0 - pause_ratio))

        # 말한 덩어리(구간) 목록 — 쉼 0.3초 미만은 같은 덩어리로 합침.
        # 문장 전체에 리듬(쉼 위치·구간별 속도)을 입힐 때 사용.
        segments = []
        if len(idx) >= 2:
            runs = []
            start = prev = int(idx[0])
            for i in idx[1:]:
                i = int(i)
                if i == prev + 1:
                    prev = i
                    continue
                runs.append([start, prev])
                start = prev = i
            runs.append([start, prev])
            merged = []
            for a, b in runs:
                if merged and (a - merged[-1][1]) * 0.01 < 0.3:
                    merged[-1][1] = b
                else:
                    merged.append([a, b])
            for k, (a, b) in enumerate(merged):
                gap = (merged[k + 1][0] - b) * 0.01 if k + 1 < len(merged) else 0.0
                segments.append({"dur": round((b - a + 1) * 0.01, 2), "gap": round(gap, 2)})

        # ── ② 에너지 / 볼륨 — 말한 구간만으로 측정 ────────
        # 녹음 종료 조건(1.5초 무음) 때문에 항상 붙는 무음 꼬리가
        # 평균을 희석시키지 않도록, 소리가 있는 프레임만 사용한다.
        sp = frame_rms[speech_mask]
        rms = float(np.sqrt(np.mean(sp ** 2))) if len(sp) else float(np.sqrt(np.mean(y ** 2)))
        # 기준: 본인 평소 음량(기준값 3회 이상 쌓인 뒤), 그 전엔 일반 대화 기준치
        b0 = _load_baseline()
        if b0.get("rms") and int(b0.get("count") or 0) >= 3:
            ref_rms = max(0.03, float(b0["rms"]))
        else:
            ref_rms = _RMS_NORMAL
        energy_level = min(rms / ref_rms, 2.0)
        volume = round(min(1.0, rms / 0.22), 2)

        # ── ③ 음정(F0) — 높이·방향·범위·떨림·유성음 비율 ──
        pitch_mean = None
        pitch_std = 0.0
        pitch_trend = "flat"
        voiced_ratio = 0.0
        jitter = 0.0
        if librosa is not None:
            try:
                f0, _, _ = librosa.pyin(y, fmin=75, fmax=450, sr=sample_rate)
                voiced = f0[~np.isnan(f0)]
                voiced_ratio = float(len(voiced)) / max(1, len(f0))
                if len(voiced) >= 6:
                    pitch_mean = float(np.median(voiced))
                    pitch_std = float(np.std(voiced))
                    third = max(2, len(voiced) // 3)
                    start_f0 = float(np.mean(voiced[:third]))
                    end_f0 = float(np.mean(voiced[-third:]))
                    ratio = (end_f0 - start_f0) / (start_f0 + 1e-6)
                    if ratio > 0.08:
                        pitch_trend = "rising"
                    elif ratio < -0.08:
                        pitch_trend = "falling"
                    # 프레임 간 F0 변화율 → 목소리 떨림(jitter)
                    diffs = np.abs(np.diff(voiced))
                    jitter = float(np.mean(diffs)) / (pitch_mean + 1e-6)
            except Exception:
                pass
        if jitter < 0.02:
            stability = "stable"
        elif jitter < 0.06:
            stability = "normal"
        else:
            stability = "shaky"

        # ── ④ 말속도 추정 (음향 기반 — STT 텍스트로 나중에 보정) ──
        syl_per_sec = None
        if librosa is not None:
            try:
                onsets = librosa.onset.onset_detect(y=y, sr=sample_rate, units="time")
                if len(onsets) >= 2:
                    syl_per_sec = float(len(onsets)) / speech_time
            except Exception:
                pass
        speed = 1.0
        if syl_per_sec:
            speed = round(max(0.7, min(1.6, syl_per_sec / _SYL_PER_SEC_NORMAL)), 2)

        # ── ⑤ 화자 기준값 대비 음높이 배율 ────────────────
        b = _load_baseline()
        pitch_ratio = 1.0
        if pitch_mean and b.get("pitch") and int(b.get("count") or 0) >= 3:
            pitch_ratio = round(pitch_mean / float(b["pitch"]), 2)

        # ── ⑥ 감정/스타일 분류 (음향 특징만 사용) ─────────
        emotion, style = _classify(
            energy=energy_level, pitch_ratio=pitch_ratio, trend=pitch_trend,
            stability=stability, voiced_ratio=voiced_ratio, duration=speech_span,
            speed=speed, pitch_std=pitch_std,
        )

        _update_baseline(pitch_mean, rms, energy_level)

        return {
            # 최종 메타데이터 (TTS 전달용)
            "emotion": emotion,
            "style": style,
            "pitch": pitch_ratio,
            "speed": speed,
            "energy": round(energy_level, 2),
            "volume": volume,
            "pause": pause,
            "intonation": pitch_trend,
            "stability": stability,
            # 원시 특징
            "pitch_mean": pitch_mean,
            "pitch_std": round(pitch_std, 1),
            "voiced_ratio": round(voiced_ratio, 2),
            "duration": round(duration, 2),
            "speech_duration": round(speech_span, 2),
            "segments": segments,
            "syl_per_sec": round(syl_per_sec, 2) if syl_per_sec else None,
            "analyzed_at": time.time(),
            # 하위호환 (기존 코드가 쓰는 키)
            "energy_level": energy_level,
            "pitch_trend": pitch_trend,
        }
    except Exception:
        return {}


def _classify(*, energy, pitch_ratio, trend, stability, voiced_ratio,
              duration, speed, pitch_std) -> tuple:
    """음향 특징 → (emotion, style). 확신이 없으면 neutral/normal."""
    # 짧은 발화(0.6초 미만)는 분석 재료가 부족해 오판이 잦다.
    # 프리셋 오판은 목소리 자체를 바꿔버리므로(다른 사람처럼 들림),
    # 명백한 소리침이 아니면 무조건 중립으로 둔다.
    if duration < 0.6:
        if energy >= 1.7:
            return "angry", "shouting"
        return "neutral", "normal"
    # 속삭임: 유성음이 거의 없고 작게 말함
    if voiced_ratio < 0.25 and energy < 0.6:
        return "neutral", "whisper"
    # 소리침: 매우 큰 에너지
    if energy > 1.5:
        if trend == "rising" and pitch_ratio > 1.15:
            return "surprised", "shouting"
        if pitch_ratio > 1.2 and speed >= 1.0:
            return "happy", "shouting"      # 신나서 지르는 소리
        return "angry", "shouting"
    # 울먹임: 목소리 떨림 + 크지 않은 소리
    if stability == "shaky" and energy < 1.1 and trend != "rising":
        return "sad", "tearful"
    # 슬픔: 작고 낮고 끝이 내려감
    if energy < 0.7 and trend == "falling" and pitch_ratio < 0.97:
        return "sad", "soft"
    # 놀람: 짧은 발화 + 높은 음 + 끝이 올라감
    if duration < 1.3 and pitch_ratio > 1.15 and trend == "rising":
        return "surprised", "exclaim"
    # 화남: 큰 에너지 + 끝이 안 올라감 (+ 빠른 말)
    if energy > 1.3 and trend in ("flat", "falling"):
        return "angry", "firm"
    # 기쁨: 평소보다 높은 음 + 활기찬 에너지
    if pitch_ratio > 1.12 and energy > 1.1:
        return "happy", "bright"
    # 확신 없음 → 중립
    return "neutral", "normal"


def finalize_with_text(meta: dict, text: str) -> dict:
    """STT 텍스트가 나온 뒤 음절 수로 말속도(speed)를 정밀 보정한다."""
    try:
        if not meta or not text:
            return meta
        syllables = sum(1 for ch in text if "가" <= ch <= "힣" or ch.isdigit())
        # 무음 꼬리를 제외한 실제 발화 구간 길이 사용
        duration = float(meta.get("speech_duration") or meta.get("duration") or 0)
        if syllables >= 2 and duration > 0.3:
            pause_ratio = {"short": 0.05, "medium": 0.2, "long": 0.35}.get(meta.get("pause"), 0.1)
            speech_time = max(0.2, duration * (1.0 - pause_ratio))
            rate = syllables / speech_time
            meta["syl_per_sec"] = round(rate, 2)
            meta["speed"] = round(max(0.7, min(1.6, rate / _SYL_PER_SEC_NORMAL)), 2)
    except Exception:
        pass
    return meta


def compact_json(meta: dict) -> str:
    """로그용 — 핵심 메타데이터만 JSON 문자열로."""
    keys = ("emotion", "style", "pitch", "speed", "energy", "volume",
            "pause", "intonation", "stability")
    try:
        return json.dumps({k: meta.get(k) for k in keys if k in meta}, ensure_ascii=False)
    except Exception:
        return "{}"


# ──────────────────────────────────────────────────────────
# 말 리듬 → 문장 표기 (쉼 위치·구간별 늘임 재현)
# ──────────────────────────────────────────────────────────

# 중성 인덱스(0~20) → 늘임 모음 글자 (ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ)
_VOWEL_TAIL = {
    0: "아", 1: "애", 2: "아", 3: "애", 4: "어", 5: "에", 6: "어",
    7: "에", 8: "오", 9: "아", 10: "애", 11: "에", 12: "오", 13: "우",
    14: "어", 15: "에", 16: "이", 17: "우", 18: "으", 19: "이", 20: "이",
}
# 늘임 모음 글자 → 중성 인덱스 (받침 음절 분해 조합용)
_VOWEL_JUNG = {"아": 0, "애": 1, "어": 4, "에": 5, "오": 8, "우": 13, "으": 18, "이": 19}


def drawl_syllable(ch: str):
    """한 음절을 늘임 표기로 바꾼다: 참→차암, 래→래애. 불가하면 None."""
    if not ch or not ("가" <= ch <= "힣"):
        return None
    code = ord(ch) - 0xAC00
    jong = code % 28
    jung = (code // 28) % 21
    vowel = _VOWEL_TAIL.get(jung)
    if not vowel:
        return None
    if jong == 0:
        return ch + vowel                                   # 래 → 래애
    vj = _VOWEL_JUNG.get(vowel)
    if vj is None:
        return None
    return chr(0xAC00 + code - jong) + chr(0xAC00 + (11 * 21 + vj) * 28 + jong)  # 참 → 차암


import re as _re


def _finalize_drawl(text: str) -> str:
    """문장 끝 음절 늘임 + 끝맺음을 말줄임표로 (물음표·느낌표는 유지)."""
    t = (text or "").rstrip()
    if not t:
        return text
    m = _re.match(r"^(.*?)([.!?…。！？\s]*)$", t, _re.S)
    base, tail = m.group(1), m.group(2)
    if base:
        d = drawl_syllable(base[-1])
        if d:
            base = base[:-1] + d
    if tail.strip() in ("", ".", "…"):
        tail = "..."
    return base + tail


def apply_prosody_to_text(meta: dict, text: str, source_text: str | None = None) -> str:
    """측정된 말 리듬을 문장 전체 표기에 입힌다.

    - 말 덩어리 사이 쉼(0.3초 이상) → 해당 위치에 "..." 삽입
    - 천천히 말한 덩어리 → 그 덩어리 마지막 음절 늘임 표기 (차암/래애)
    - 발화 전체가 느리면(속도 0.8↓) 문장 끝 늘임 + "..."
    빠르고 쉼 없는 발화는 문장이 그대로 돌아온다.

    source_text(사용자 원문)와 text(실제 발화문)의 길이가 크게 다르면
    (의역된 경우) 위치 정렬이 불가능하므로 문장 끝 처리만 적용한다.
    """
    try:
        if not meta or not text:
            return text
        t = text
        segs = meta.get("segments") or []
        speed = float(meta.get("speed") or 1.0)

        # 의역 여부 판단 — 음절 수가 25% 넘게 다르면 위치 정렬 포기
        aligned = True
        if source_text:
            a = sum(1 for c in source_text if "가" <= c <= "힣")
            b = sum(1 for c in t if "가" <= c <= "힣")
            if a == 0 or b == 0 or abs(a - b) / max(a, b) > 0.25:
                aligned = False

        if aligned and len(segs) >= 2:
            chars = list(t)
            syl_pos = [i for i, c in enumerate(chars) if "가" <= c <= "힣"]
            total = len(syl_pos)
            total_dur = sum(float(s.get("dur") or 0) for s in segs)
            if total >= 3 and total_dur > 0:
                inserts = []   # (문자 위치, 이 덩어리가 느렸는지)
                cum = 0.0
                syl_cursor = 0
                for s in segs[:-1]:
                    dur = float(s.get("dur") or 0)
                    cum += dur
                    n = max(1, min(total - 1, int(round(total * cum / total_dur))))
                    seg_syls = max(1, n - syl_cursor)
                    rate = seg_syls / dur if dur > 0.05 else 99.0
                    inserts.append((syl_pos[n - 1], rate <= 3.2))
                    syl_cursor = n
                # 뒤에서부터 적용해 인덱스가 밀리지 않게 한다
                for pos, slow in reversed(inserts):
                    rep = chars[pos]
                    if slow:
                        d = drawl_syllable(rep)
                        if d:
                            rep = d
                    chars[pos] = rep + "..."
                t = "".join(chars)
                t = _re.sub(r"\.\.\.\s*\.\.\.", "...", t)   # 중복 마커 정리

        # 발화 전체가 느림 → 문장 끝 늘임
        if 0 < speed <= 0.8:
            t = _finalize_drawl(t)
        return t
    except Exception:
        return text


# ──────────────────────────────────────────────────────────
# TTS 엔진별 파라미터 변환
# ──────────────────────────────────────────────────────────

# Typecast ssfm-v30 공식 감정 프리셋: normal/happy/sad/angry/whisper/toneup/tonedown
_TYPECAST_PRESET = {
    "angry": "angry",
    "happy": "happy",
    "sad": "sad",
    "surprised": "toneup",
}


def typecast_params(meta: dict) -> dict:
    """감정 메타데이터 → Typecast API 파라미터.

    반환: {"prompt": dict|None, "volume": int, "audio_pitch": int, "audio_tempo": float}
    prompt가 None이면 기존 smart 모드를 그대로 쓰라는 뜻.
    """
    out = {"prompt": None, "volume": None, "audio_pitch": None, "audio_tempo": None}
    if not meta:
        return out
    emotion = str(meta.get("emotion") or "neutral")
    style = str(meta.get("style") or "normal")
    energy = float(meta.get("energy") or 1.0)
    pitch = float(meta.get("pitch") or 1.0)
    speed = float(meta.get("speed") or 1.0)
    volume = float(meta.get("volume") or 0.6)

    # 감정 프리셋 — 속삭임은 감정과 무관하게 whisper 프리셋 사용
    preset = None
    if style == "whisper":
        preset = "whisper"
    elif emotion in _TYPECAST_PRESET:
        preset = _TYPECAST_PRESET[emotion]
    if preset:
        # 강도: 에너지가 셀수록 강하게 — 단 1.2 초과 시 목소리 음색이 무너져
        # (얇아짐·단어마다 톤 널뜀) 1.2를 상한으로 고정 (2026-07-23 청취 확인)
        intensity = 0.7 + max(0.0, energy - 0.8) * 0.5
        if style in ("tearful", "soft", "whisper"):
            intensity = min(intensity, 1.0)
        out["prompt"] = {
            "emotion_type": "preset",
            "emotion_preset": preset,
            "emotion_intensity": round(max(0.5, min(1.2, intensity)), 2),
        }

    # ⚠ 기계식 변형 금지 (2026-07-23 사용자 지시)
    # audio_pitch(높이 이동)·audio_tempo(배속)는 목소리를 헬륨처럼 얇게 만들거나
    # 원래 음색과 뒤섞이게 함. 감정 표현은 프리셋에만 맡기고 둘 다 고정한다.
    out["audio_pitch"] = 0
    out["audio_tempo"] = 1.0

    # 볼륨: 기본 100, 소리침 최대 120 / 속삭임 최소 65 (볼륨은 음색에 영향 없음)
    vol = int(round(100 * (0.65 + 0.5 * min(1.0, volume) + 0.15 * max(0.0, energy - 1.0))))
    if style == "whisper":
        vol = min(vol, 80)
    out["volume"] = max(65, min(120, vol))
    return out


def edge_params(meta: dict) -> dict:
    """감정 메타데이터 → Edge TTS 파라미터.
    ⚠ 높이·속도 조작 금지(2026-07-23 사용자 지시) — 볼륨만 반영한다."""
    out = {}
    if not meta:
        return out
    try:
        energy = float(meta.get("energy") or 1.0)
        out["volume"] = f"{max(-40, min(40, int(round((energy - 1.0) * 40)))):+d}%"
    except Exception:
        return {}
    return out


# Supertone PLAY 스타일 (보이스별 지원이 달라 실패 시 neutral 폴백 필요)
_SUPERTONE_STYLE = {
    "angry": "angry",
    "happy": "happy",
    "sad": "sad",
}


def supertone_style(meta: dict) -> str:
    if not meta:
        return "neutral"
    return _SUPERTONE_STYLE.get(str(meta.get("emotion") or ""), "neutral")
