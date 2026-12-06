import os
import sys
import time
import re
import random
import asyncio
import json
import threading
from pathlib import Path
from typing import Callable, List, Optional, Union
import numpy as np
try:
    import librosa
except Exception:
    librosa = None

try:
    import soundfile
except Exception:
    soundfile = None

try:
    import sounddevice as sd
except Exception:
    sd = None

try:
    import edge_tts
except Exception:
    edge_tts = None
import requests

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
try:
    import config
except ImportError:
    from Common import config

try:
    import voice_emotion
except ImportError:
    try:
        from Common import voice_emotion
    except Exception:
        voice_emotion = None
except Exception:
    voice_emotion = None

class BargeInDetector:
    def __init__(self, threshold=0.015, check_interval=0.1):
        self.threshold = threshold
        self.check_interval = check_interval
        self.last_check_time = 0
        self.is_speaking = False
        
    def has_barge_in(self):
        current_time = time.time()
        if current_time - self.last_check_time < self.check_interval:
            return False
            
        self.last_check_time = current_time
        
        try:
            # Short recording to check volume
            # Note: This is a blocking call for duration seconds
            duration = 0.1
            fs = 16000
            try:
                if sd is None:
                    return False
                recording = sd.rec(int(duration * fs), samplerate=fs, channels=1, dtype='float32')
                sd.wait()
                volume = np.linalg.norm(recording) * 10
                return volume > self.threshold
            except Exception:
                return False
        except Exception:
            return False

class TTSEngine:
    def __init__(self):
        self.output_dir = Path(__file__).resolve().parent.parent / "tts_output"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._counter = 0
        self.provider = getattr(config, "TTS_PROVIDER", "edge")
        self.english_mode = False   # 영어 통역 모드: 한국어 발음 전처리(영어→한글·숫자 한글화) 스킵
        self.edge_voice = getattr(config, "EDGE_TTS_VOICE", "ko-KR-SunHiNeural")
        self.edge_rate = getattr(config, "EDGE_TTS_RATE", "+0%")
        self.edge_pitch = getattr(config, "EDGE_TTS_PITCH", "+0Hz")

        # ElevenLabs settings
        self.eleven_api_key = getattr(config, "ELEVENLABS_API_KEY", "")
        self.eleven_voice_id = getattr(config, "ELEVENLABS_VOICE_ID", "")

        # Typecast settings
        self.typecast_api_key = getattr(config, "TYPECAST_API_KEY", "")
        self.typecast_voice_id = getattr(config, "TYPECAST_VOICE_ID", "")
        self.typecast_model = getattr(config, "TYPECAST_MODEL", "ssfm-v30")
        self.typecast_emotion = getattr(config, "TYPECAST_EMOTION", "smart")
        self.typecast_audio_pitch = float(getattr(config, "TYPECAST_AUDIO_PITCH", 0) or 0)
        self.typecast_audio_tempo = float(getattr(config, "TYPECAST_AUDIO_TEMPO", 1) or 1)

        self._typecast_voices_cache = {}
        self._typecast_voices_cache_ts = 0.0
        self.last_error = ""

        # Supertone PLAY settings
        self.supertone_api_key = getattr(config, "SUPERTONE_API_KEY", "")
        self.supertone_voice_id = getattr(config, "SUPERTONE_VOICE_ID", "")
        self.supertone_model = getattr(config, "SUPERTONE_MODEL", "v2")

        print(f"[TTS] Initialized with provider: {self.provider}")

    def _run_coro_blocking(self, coro):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)

        result = {"value": None, "error": None}
        done = threading.Event()

        def runner():
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                result["value"] = loop.run_until_complete(coro)
            except Exception as e:
                result["error"] = e
            finally:
                try:
                    loop.close()
                except Exception:
                    pass
                done.set()

        t = threading.Thread(target=runner, daemon=True)
        t.start()
        done.wait()
        if result["error"]:
            raise result["error"]
        return result["value"]

    def _preprocess_tts_text_ko(self, text: str) -> str:
        """한국어 TTS 발음 전처리 — Typecast/Edge 공통 적용.

        처리 순서:
        1. 색상 태그·괄호 제거
        2. 영어 약어 → 한국어 발음
        3. 숫자+단위 → 한국어 읽기
        4. 접속사 앞 쉼표 삽입
        5. 문장 끝 마침표 보장 (억양 안정화)
        """
        t = (text or "").strip()
        if not t:
            return t

        # ── 1. HTML/Unity 색상 태그 제거 ──────────────────────────────
        t = re.sub(r'</?color(?:=[^>]*)?>|</?[biu]>', '', t)
        # 괄호 및 내용 제거 (40자 이하)
        t = re.sub(r'\((?:[^)]{0,40})\)', ' ', t)
        t = re.sub(r'\[[^\]]{0,40}\]', ' ', t)
        t = re.sub(r'\{[^}]{0,40}\}', ' ', t)

        # ── 2. 영어 약어 → 한국어 발음 ──────────────────────────────
        # 한국어 문자(가-힣)가 뒤에 올 수 있어서 \b 대신 (?<![a-zA-Z])...(?![a-zA-Z]) 사용
        _W = r'(?<![a-zA-Z])'  # 앞에 영문자 없음
        _w = r'(?![a-zA-Z])'   # 뒤에 영문자 없음
        en_map = [
            (_W + r'AI' + _w, '에이아이'),
            (_W + r'DPS' + _w, '디피에스'),
            (_W + r'HPS' + _w, '에이치피에스'),
            (_W + r'OW2' + _w, '오버워치 투'),
            (_W + r'OW' + _w, '오버워치'),
            (_W + r'HP' + _w, '에이치피'),
            (_W + r'OP' + _w, '오피'),
            (_W + r'GG' + _w, '지지'),
            (_W + r'BG' + _w, '비지'),
            (_W + r'FPS' + _w, '에프피에스'),
            (_W + r'RPG' + _w, '알피지'),
            (_W + r'BGM' + _w, '비지엠'),
            (_W + r'OBS' + _w, '오비에스'),
            (_W + r'API' + _w, '에이피아이'),
            (_W + r'NPC' + _w, '엔피씨'),
            (_W + r'PC' + _w, '피씨'),
            (_W + r'PVP' + _w, '피브이피'),
            (_W + r'PVE' + _w, '피브이이'),
            (_W + r'UI' + _w, '유아이'),
            (_W + r'[Oo][Kk]' + _w, '오케이'),
            (_W + r'LOL' + _w, '롤'),
            (_W + r'DOTA' + _w, '도타'),
            (_W + r'DMG' + _w, '데미지'),
            (_W + r'CD' + _w, '쿨다운'),
            (_W + r'CC' + _w, '군중제어'),
            (_W + r'ULT' + _w, '궁극기'),
            (_W + r'AOE' + _w, '광역기'),
        ]
        for pat, repl in en_map:
            t = re.sub(pat, repl, t)

        # ── 3. 숫자+단위 → 한국어 읽기 ────────────────────────────────
        # 순서 중요: 긴 단위(mg, km, cm, mm, ml, kcal)를 짧은 것(g, m, l)보다 먼저 처리
        unit_subs = [
            (r'(\d+(?:\.\d+)?)\s*kcal\b', r'\1 킬로칼로리'),
            (r'(\d+(?:\.\d+)?)\s*mg\b',   r'\1 밀리그램'),
            (r'(\d+(?:\.\d+)?)\s*kg\b',   r'\1 킬로그램'),
            (r'(\d+(?:\.\d+)?)\s*mm\b',   r'\1 밀리미터'),
            (r'(\d+(?:\.\d+)?)\s*km\b',   r'\1 킬로미터'),
            (r'(\d+(?:\.\d+)?)\s*cm\b',   r'\1 센티미터'),
            (r'(\d+(?:\.\d+)?)\s*ml\b',   r'\1 밀리리터'),
            (r'(\d+(?:\.\d+)?)\s*m\b(?![a-zA-Z])', r'\1 미터'),
            (r'(\d+(?:\.\d+)?)\s*g\b(?![a-zA-Z])', r'\1 그램'),
            (r'(\d+(?:\.\d+)?)\s*l\b(?![a-zA-Z])',  r'\1 리터'),
            (r'(\d+(?:\.\d+)?)\s*%',       r'\1 퍼센트'),
            (r'(\d+(?:\.\d+)?)\s*°C',      r'\1도'),
            (r'(\d+(?:\.\d+)?)\s*°',       r'\1도'),
            (r'(\d+(?:\.\d+)?)\s*k\b(?![a-zA-Z])', r'\1 케이'),
        ]
        for pat, repl in unit_subs:
            t = re.sub(pat, repl, t, flags=re.IGNORECASE)

        # ── 4. 쉼표 적극 삽입 ─────────────────────────────────────────
        # 4-a. 접속사 앞 쉼표 (이미 쉼표 없을 때)
        conjunctions = ['그런데', '근데', '그리고', '그래서', '그러니까',
                        '하지만', '그렇지만', '아니면', '혹시', '그러면',
                        '왜냐하면', '그런데도', '그래도', '그러나', '반면',
                        '그뿐만', '더불어', '이처럼', '이렇게']
        for conj in conjunctions:
            t = re.sub(r'([가-힣0-9])\s+(' + conj + r')(\s)', r'\1, \2\3', t)

        # 4-b. 연결어미 뒤 쉼표 — 종속절 끝에서 주절로 넘어갈 때
        # 한국어 연결어미는 단순히 마지막 음절로 판단
        # -서 (이유·수단): "해서 " → "해서, "
        t = re.sub(r'([가-힣]{2,}서)\s+(?=[가-힣])', r'\1, ', t)
        # -면 (조건): "하면 " → "하면, "
        t = re.sub(r'([가-힣]{2,}면)\s+(?=[가-힣])', r'\1, ', t)
        # -는데/은데/ㄴ데 (배경·대조): "있는데 " → "있는데, ", "아닌데 " → "아닌데, "
        # ㄴ받침 여부: 한국어 유니코드 (ord(c) - 0xAC00) % 28 == 4
        def _nde_comma(m):
            w = m.group(1)
            if w.endswith('는데') or w.endswith('은데'):
                return w + ', '
            if len(w) >= 2 and w[-1] == '데' and '가' <= w[-2] <= '힣':
                if (ord(w[-2]) - 0xAC00) % 28 == 4:   # 종성 ㄴ (아닌데·사람인데·힘든데 등)
                    return w + ', '
            return m.group(0)
        t = re.sub(r'([가-힣]+데)\s+(?=[가-힣])', _nde_comma, t)
        # -고 (나열·순서): "먹고 " → "먹고, " (단순히 고로 끝나는 경우)
        t = re.sub(r'([가-힣]{2,}고)\s+(?=[가-힣]{2})', r'\1, ', t)

        # 4-c. 문두 부사·삽입어 뒤 쉼표
        # "일단 가자" → "일단, 가자" / "사실 몰랐어" → "사실, 몰랐어"
        intro_adverbs = ['일단', '사실', '아무튼', '솔직히', '근데', '그래도',
                         '그리고', '아무래도', '어쨌든', '여기서', '거기서',
                         '진짜로', '솔직하게', '아마도', '아직도', '이미',
                         '갑자기', '보통', '항상', '사실은', '그냥']
        for adv in intro_adverbs:
            # 문장 시작이거나 마침표·쉼표 뒤에 등장하는 경우만
            t = re.sub(r'(^|(?<=[.!?])\s+)(' + adv + r')\s+(?=[가-힣])',
                       lambda m: (m.group(1) or '') + m.group(2) + ', ', t)

        # 4-d. 연속 쉼표 / 공백+쉼표 정리
        t = re.sub(r',\s*,', ',', t)
        t = re.sub(r'\s*,\s*', ', ', t)

        # ── 5. 문장 끝 마침표 보장 (억양 안정화) ─────────────────────
        # Typecast 등 TTS가 마침표 없는 절을 '미완성 문장'으로 인식해 억양을 올리는 현상 방지
        t = re.sub(r'\s+', ' ', t).strip()
        if t and t[-1] not in '.!?…。！？':
            t = t + '.'

        return t

    def _preprocess_text(self, text: str) -> str:
        if (text or "").lstrip().startswith("<speak"):
            return text

        # 영어 통역 모드: 한글 발음 전처리를 건너뛰고 영어 텍스트를 그대로 발화
        if getattr(self, "english_mode", False):
            t = re.sub(r'</?color(?:=[^>]*)?>|</?[biu]>', '', text or '')
            t = re.sub(r'[^\x00-\x7F\s.,?!:\'\"-]', ' ', t)   # 이모지·비ASCII 제거
            return re.sub(r'\s+', ' ', t).strip()

        # ── 한국어 TTS 전용 전처리 (숫자·영어·괄호 먼저 처리) ──────
        text = self._preprocess_tts_text_ko(text)

        # Remove emojis and special chars but keep punctuation
        text = re.sub(r'[^\w\s가-힣[\].,?!:-]', ' ', text)

        # Simple Choseong conversion map
        replacements = {
            "ㅋㅋ": "하하", "ㅎㅎ": "하하", "ㅇㅇ": "응",
            "ㄴㄴ": "아니", "ㄱㄱ": "가자", "ㄷㄷ": "덜덜", "ㅠㅠ": "흑흑"
        }
        for k, v in replacements.items():
            text = text.replace(k, v)

        # Handle isolated consonants
        text = text.replace("ㄱ", "그").replace("ㄴ", "은")
        # 전처리 후 공백 정리
        text = re.sub(r'\s+', ' ', text).strip()
        # 특수문자 제거 과정에서 문장 끝 부호(…·전각 등)가 사라졌으면 마침표 복원.
        # 부호가 없으면 Typecast가 끝을 올려 읽어 감탄사("아이고")가 어색하게 상승한다.
        if text and text[-1] not in '.!?:':
            text = text + '.'
        return text

    def _sanitize_typecast_text(self, text: str, *, aggressive: bool = False) -> str:
        t = (text or "").strip()
        if not t:
            return ""
        t = t.replace("\r", " ").replace("\n", " ")
        t = re.sub(r"\[[^\]]+\]", " ", t)
        t = t.replace("…", ".")
        t = t.replace("—", "-").replace("–", "-")
        t = t.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
        if aggressive:
            t = re.sub(r"[^0-9A-Za-z가-힣ㄱ-ㅎㅏ-ㅣ\s]", " ", t)
        else:
            t = re.sub(r"[^0-9A-Za-z가-힣ㄱ-ㅎㅏ-ㅣ\s\.,!\?-]", " ", t)
        t = re.sub(r"\s+", " ", t).strip()
        t = re.sub(r"\.{4,}", "...", t)  # 4점 이상만 정리 — "..."(3점) 포즈 마커 보존
        t = re.sub(r"\s*\.\s*", ". ", t).strip()
        if len(t) > 420:
            t = t[:420].rstrip()
        return t

    def _split_into_phrases(self, text: str) -> List[str]:
        # Split by punctuation for natural pauses
        parts = re.split(r'([.?!]+)', text)
        phrases = []
        current = ""
        for p in parts:
            if re.match(r'[.?!]+', p):
                current += p
                phrases.append(current.strip())
                current = ""
            else:
                current += p
        if current.strip():
            phrases.append(current.strip())
        return [p for p in phrases if p]

    def _apply_audio_fx(self, input_path: Path, speed: float = 1.0, pitch_semitones: int = 0) -> Optional[Path]:
        try:
            if librosa is None or soundfile is None:
                return input_path
            # Skip if no FX needed
            if abs(speed - 1.0) < 1e-6 and pitch_semitones == 0 and input_path.suffix.lower() == ".wav":
                return input_path

            y, sr = librosa.load(str(input_path), sr=None, mono=True)
            if y is None: return input_path
            
            if pitch_semitones != 0:
                y = librosa.effects.pitch_shift(y, sr=sr, n_steps=pitch_semitones)
            if abs(speed - 1.0) >= 1e-6:
                y = librosa.effects.time_stretch(y, rate=speed)

            # Save as wav for compatibility
            out_path = input_path.with_name(f"{input_path.stem}_fx.wav")
            soundfile.write(str(out_path), y, sr)
            return out_path
        except Exception as e:
            print(f"[TTS FX Error] {e}")
            return input_path

    async def _generate_edge_tts(self, text: str, output_path: str, emotion_meta: Optional[dict] = None):
        if edge_tts is None:
            print("[TTS Error] edge-tts 모듈???�어 Edge-TTS�??�용?????�습?�다.")
            return
        if not text.strip():
            print(f"[TTS Error] ?�스?��? 비어?�어 Edge-TTS�??�행?????�습?�다.")
            return

        if (text or "").lstrip().startswith("<speak"):
            speech_text = text
        else:
            # ?/! 보존 — Edge TTS도 문장부호로 억양을 결정함
            speech_text = re.sub(r'\.{4,}', '...', text)

        # 감정 메타데이터 → rate/pitch/volume 반영 (Edge는 감정 프리셋 미지원)
        rate, pitch = self.edge_rate, self.edge_pitch
        kwargs = {}
        if emotion_meta and voice_emotion is not None:
            try:
                ep = voice_emotion.edge_params(emotion_meta)
                if ep.get("rate"):
                    rate = ep["rate"]
                if ep.get("pitch"):
                    pitch = ep["pitch"]
                if ep.get("volume"):
                    kwargs["volume"] = ep["volume"]
            except Exception:
                kwargs = {}

        try:
            communicate = edge_tts.Communicate(speech_text, self.edge_voice, rate=rate, pitch=pitch, **kwargs)
        except TypeError:
            # 구버전 edge-tts는 volume 파라미터가 없음
            communicate = edge_tts.Communicate(speech_text, self.edge_voice, rate=rate, pitch=pitch)
        await communicate.save(output_path)

    def _generate_eleven_tts(self, text: str, output_path: str):
        if not self.eleven_api_key or not self.eleven_voice_id:
            print("[TTS] ElevenLabs API key or voice id is not set. Falling back to Edge.")
            try:
                self._run_coro_blocking(self._generate_edge_tts(text, output_path))
            except Exception:
                pass
            return
            
        speech_text = self._sanitize_typecast_text(text, aggressive=False)
        if not speech_text:
            self.last_error = "Typecast ?�처�????�스?��? 비어?�어"
            print(f"[TTS] {self.last_error}")
            return
            
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.eleven_voice_id}"
        headers = {
            "xi-api-key": self.eleven_api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        }
        payload = {
            "text": speech_text,
            "model_id": "eleven_multilingual_v2",
            "voice_settings": {
                "stability": 0.5,
                "similarity_boost": 0.8,
                "style": 0.3,
                "use_speaker_boost": True,
            },
        }
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=30)
            if resp.status_code != 200:
                print(f"[TTS] ElevenLabs error: {resp.status_code} {resp.text}")
                try:
                    self._run_coro_blocking(self._generate_edge_tts(text, output_path))
                except Exception:
                    pass
            else:
                with open(output_path, "wb") as f:
                    f.write(resp.content)
        except Exception as e:
            print(f"[TTS] ElevenLabs Exception: {e}")
            try:
                self._run_coro_blocking(self._generate_edge_tts(text, output_path))
            except Exception:
                pass

    def _generate_supertone_tts(self, text: str, output_path: str, emotion_meta: Optional[dict] = None):
        """Supertone PLAY API — model 파라미터 불필요, 응답은 audio/wav"""
        self.last_error = ""
        if not self.supertone_api_key or not self.supertone_voice_id:
            self.last_error = "Supertone API key 또는 voice id가 비어있어"
            print(f"[TTS] {self.last_error}")
            return
        url = f"https://supertoneapi.com/v1/text-to-speech/{self.supertone_voice_id}"
        headers = {
            "x-sup-api-key": self.supertone_api_key,
            "Content-Type": "application/json",
        }
        style = "neutral"
        if emotion_meta and voice_emotion is not None:
            try:
                style = voice_emotion.supertone_style(emotion_meta)
            except Exception:
                style = "neutral"
        payload = {
            "text": text,
            "language": "ko",
            "style": style,
        }
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=30)
            # 보이스가 해당 스타일 미지원 → neutral로 재시도
            if resp.status_code != 200 and style != "neutral":
                payload["style"] = "neutral"
                resp = requests.post(url, json=payload, headers=headers, timeout=30)
            if resp.status_code != 200:
                self.last_error = f"Supertone error {resp.status_code}: {resp.text[:200]}"
                print(f"[TTS] {self.last_error}")
            else:
                with open(output_path, "wb") as f:
                    f.write(resp.content)
                print(f"[TTS] Supertone OK: {len(resp.content)} bytes -> {output_path}")
        except Exception as e:
            self.last_error = str(e)
            print(f"[TTS] Supertone Exception: {e}")

    def _generate_typecast_tts(self, text: str, output_path: str, *, tempo_override: str | None = None, pitch_override: float | None = None, emotion_meta: Optional[dict] = None):
        self.last_error = ""
        if not self.typecast_api_key or not self.typecast_voice_id:
            self.last_error = "Typecast API key ?�는 voice id가 비어?�어"
            print(f"[TTS] {self.last_error}")
            return

        try:
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
        except Exception:
            pass
            
        # ?/! 보존 — Typecast smart emotion이 문장부호로 억양을 판단함
        speech_text = re.sub(r'\.{4,}', '...', text)

        url = "https://api.typecast.ai/v1/text-to-speech"
        headers = {
            "X-API-KEY": self.typecast_api_key,
            "Content-Type": "application/json",
        }
        
        model = self._resolve_typecast_model(self.typecast_voice_id, preferred=self.typecast_model)
        try:
            print(f"[TTS] Typecast synth voice={self.typecast_voice_id} model={model} format={'mp3' if output_path.endswith('.mp3') else 'wav'}")
        except Exception:
            pass
        # 감정 메타데이터 → Typecast 파라미터 변환 (원본 화자의 말투 보존)
        emo = {"prompt": None, "volume": None, "audio_pitch": None, "audio_tempo": None}
        if emotion_meta and voice_emotion is not None:
            try:
                emo = voice_emotion.typecast_params(emotion_meta)
            except Exception:
                emo = {"prompt": None, "volume": None, "audio_pitch": None, "audio_tempo": None}

        # 배속 — 모든 발화 동일(config 기본값). 발화 길이별 차등 없이 일정한 정상 속도로.
        _tempo = tempo_override if tempo_override is not None else (emo["audio_tempo"] if emo.get("audio_tempo") is not None else self.typecast_audio_tempo)

        payload = {
            "voice_id": self.typecast_voice_id,
            "text": speech_text,
            "model": model,
            "output": {
                "volume": emo["volume"] if emo.get("volume") is not None else 100,
                "audio_pitch": int(round(pitch_override)) if pitch_override is not None else (emo["audio_pitch"] if emo.get("audio_pitch") is not None else int(self.typecast_audio_pitch)),
                "audio_tempo": _tempo,
                "audio_format": "mp3" if output_path.endswith(".mp3") else "wav"
            }
        }

        # 감정 프리셋(ssfm-v30)이 있으면 우선 적용, 없으면 기존 smart 모드
        if emo.get("prompt"):
            payload["prompt"] = emo["prompt"]
            try:
                print(f"[TTS] Typecast emotion: {json.dumps(emo['prompt'], ensure_ascii=False)} "
                      f"tempo={payload['output']['audio_tempo']} pitch={payload['output']['audio_pitch']} vol={payload['output']['volume']}")
            except Exception:
                pass
        elif self.typecast_emotion == "smart":
            payload["prompt"] = {"emotion_type": "smart"}

        def _post(p):
            return requests.post(url, json=p, headers=headers, timeout=30)

        try:
            resp = _post(payload)
            try:
                ct = resp.headers.get("Content-Type", "")
                ln = len(resp.content or b"")
                print(f"[TTS] Typecast HTTP {resp.status_code} ct={ct} bytes={ln}")
            except Exception:
                pass
            if resp.status_code != 200:
                msg = resp.text
                try:
                    obj = resp.json()
                    msg = json.dumps(obj, ensure_ascii=False)
                    if str(obj.get("error_code")) == "VOICE_NOT_FOUND" and "does not support model" in str(obj.get("message") or ""):
                        model2 = self._resolve_typecast_model(self.typecast_voice_id, preferred="", force_refresh=True)
                        payload2 = dict(payload)
                        payload2["model"] = model2
                        resp2 = _post(payload2)
                        if resp2.status_code == 200:
                            resp = resp2
                        else:
                            msg = resp2.text
                    if str(obj.get("error_code")) == "VALIDATION_ERROR" and "body.model" in str(obj.get("message") or ""):
                        model2 = self._resolve_typecast_model(self.typecast_voice_id, preferred="", force_refresh=True)
                        payload2 = dict(payload)
                        payload2["model"] = model2
                        resp2 = _post(payload2)
                        if resp2.status_code == 200:
                            resp = resp2
                        else:
                            msg = resp2.text
                    # 감정 프리셋 미지원(구모델 보이스 등) → smart 모드로 재시도
                    if resp.status_code != 200 and emo.get("prompt") and "prompt" in str(obj.get("message") or "").lower():
                        payload3 = dict(payload)
                        payload3["prompt"] = {"emotion_type": "smart"}
                        resp3 = _post(payload3)
                        if resp3.status_code == 200:
                            print("[TTS] Typecast 감정 프리셋 미지원 → smart 모드로 폴백")
                            resp = resp3
                        else:
                            msg = resp3.text
                except Exception:
                    pass

                try:
                    obj = resp.json()
                    if str(obj.get("error_code")) == "TTS_PRE_PROCESS_ERROR" or "TTS_PRE_PROCESS_ERROR" in str(msg):
                        speech_text2 = self._sanitize_typecast_text(text, aggressive=True)
                        if speech_text2 and speech_text2 != speech_text:
                            payload_retry = dict(payload)
                            payload_retry["text"] = speech_text2
                            resp_retry = _post(payload_retry)
                            if resp_retry.status_code == 200:
                                resp = resp_retry
                            else:
                                try:
                                    objr = resp_retry.json()
                                    msg = json.dumps(objr, ensure_ascii=False)
                                except Exception:
                                    msg = resp_retry.text
                except Exception:
                    pass

            if resp.status_code != 200:
                self.last_error = f"Typecast HTTP {resp.status_code}: {msg}"
                print(f"[TTS] Typecast error: {resp.status_code} {msg}")
                return

            content_type = resp.headers.get("Content-Type", "")
            if "application/json" in content_type:
                try:
                    data = resp.json()
                except Exception as e:
                    self.last_error = f"Typecast JSON ?�싱 ?�패: {e}"
                    print(f"[TTS] Typecast JSON parse error: {e}")
                    return

                if "result" in data and "audio_download_url" in data["result"]:
                    audio_url = data["result"]["audio_download_url"]
                    audio_resp = requests.get(audio_url, timeout=30)
                    with open(output_path, "wb") as f:
                        f.write(audio_resp.content)
                else:
                    self.last_error = f"Typecast JSON ?�답(?�디??URL ?�음): {data}"
                    print(f"[TTS] Typecast unexpected JSON response: {data}")
                    return
            else:
                with open(output_path, "wb") as f:
                    f.write(resp.content)

            if os.path.exists(output_path):
                size = os.path.getsize(output_path)
                print(f"[TTS] Generated file: {output_path}, Size: {size} bytes")
                if size < 100:
                    self.last_error = "Typecast 결과 ?�일???�무 ?�아(?�류 가??"
                    print("[TTS] Warning: File too small, might be an error message in disguise.")
                    try:
                        with open(output_path, "r", errors="ignore") as f2:
                            print(f"[TTS] File content start: {f2.read(100)}")
                    except Exception:
                        pass
            else:
                self.last_error = "Typecast HTTP 200?�데 ?�일???�성?��? ?�았??경로/권한 문제 가??"
                print(f"[TTS] {self.last_error}: {output_path}")
        except Exception as e:
            self.last_error = f"Typecast ?�외: {e}"
            print(f"[TTS] Typecast Exception: {e}")
            return

    def _resolve_typecast_model(self, voice_id: str, preferred: str = "ssfm-v30", force_refresh: bool = False) -> str:
        pref = (preferred or "").strip() or "ssfm-v30"
        vid = (voice_id or "").strip()
        if not vid or not self.typecast_api_key:
            return pref

        now = time.time()
        if force_refresh or (now - float(self._typecast_voices_cache_ts or 0.0) > 600.0) or (vid not in self._typecast_voices_cache):
            self._fetch_typecast_voices()

        models = self._typecast_voices_cache.get(vid) or []
        if not models:
            return pref
        if pref in models:
            return pref
        if "ssfm-v30" in models:
            return "ssfm-v30"
        if "ssfm-v21" in models:
            return "ssfm-v21"
        return str(models[0])

    def _fetch_typecast_voices(self) -> None:
        self._typecast_voices_cache_ts = time.time()
        self._typecast_voices_cache = {}
        if not self.typecast_api_key:
            return
        try:
            url = "https://api.typecast.ai/v2/voices"
            headers = {"X-API-KEY": self.typecast_api_key}
            resp = requests.get(url, headers=headers, timeout=20)
            if resp.status_code != 200:
                try:
                    print(f"[TTS] Typecast voices fetch failed: {resp.status_code} {resp.text}")
                except Exception:
                    pass
                self.last_error = f"Typecast voices 조회 ?�패: {resp.status_code} {resp.text}"
                return
            voices = resp.json()
            if not isinstance(voices, list):
                return
            for v in voices:
                if not isinstance(v, dict):
                    continue
                vid = str(v.get("voice_id") or "").strip()
                if not vid:
                    continue
                models = []
                for m in (v.get("models") or []):
                    if not isinstance(m, dict):
                        continue
                    ver = m.get("version")
                    if ver:
                        models.append(str(ver))
                if models:
                    self._typecast_voices_cache[vid] = models
        except Exception:
            return

    def speak_segmented(
        self, 
        text: str, 
        speaker_wav: Union[Path, str, List[str], List[Path], None] = None, 
        language: str = "ko",
        speed: float = 1.0,
        pitch_semitones: int = 0,
        output_ext: str = ".mp3",
    ) -> List[Path]:
        
        text = self._preprocess_text(text)
        if self.provider == "typecast":
            # Typecast는 전체 발화를 한 번에 합성해야 문맥 기반 억양(대화체)이 살아난다.
            # 문장별로 쪼개 보내면 각 조각이 고립 분석돼 '낭독' 톤이 되고 문장 간 억양 흐름이 끊긴다.
            # 내부 쉼표·물음표·느낌표 포즈는 Typecast 엔진이 자체 처리한다.
            phrases = [text]
        else:
            phrases = self._split_into_phrases(text)
        if not phrases: phrases = [text]

        paths = []
        
        for idx, phrase in enumerate(phrases, 1):
            if not phrase.strip(): continue
                
            ext = (output_ext or ".mp3").strip()
            if not ext.startswith("."):
                ext = "." + ext
            out_path = self.output_dir / f"tts_{self._counter}_{idx}{ext}"
            
            try:
                if self.provider == "edge":
                    self._run_coro_blocking(self._generate_edge_tts(phrase, str(out_path)))
                elif self.provider == "elevenlabs":
                    self._generate_eleven_tts(phrase, str(out_path))
                elif self.provider == "supertone":
                    # Supertone API는 audio/wav 반환 → .wav 경로로 저장
                    supra_path = out_path.with_suffix(".wav")
                    self._generate_supertone_tts(phrase, str(supra_path))
                    out_path = supra_path
                elif self.provider == "typecast":
                    self._generate_typecast_tts(phrase, str(out_path))
                    # Typecast 실패 시에만 Edge로 폴백 (이전 코드는 항상 Edge로 덮어써버리는 버그 있었음)
                    if not out_path.exists() or out_path.stat().st_size < 100:
                        self._run_coro_blocking(self._generate_edge_tts(phrase, str(out_path)))
                else:
                    self._run_coro_blocking(self._generate_edge_tts(phrase, str(out_path)))
                
                if out_path.exists():
                    fx_path = self._apply_audio_fx(out_path, speed=speed, pitch_semitones=pitch_semitones)
                    paths.append(fx_path if fx_path else out_path)
                else:
                    if self.provider == "typecast":
                        msg = str(getattr(self, "last_error", "") or "").strip()
                        if msg:
                            print(f"[TTS] Typecast no file: {msg}")
                        else:
                            print(f"[TTS] Typecast no file: output not found at {out_path}")
            except Exception as e:
                print(f"[TTS Error] {e}")
                
        self._counter += 1
        return paths

    def play_segmented(
        self, 
        text: str, 
        play_callback: Callable[[Path], None],
        speaker_wav: Union[Path, str, List[str], List[Path], None] = None, 
        language: str = "ko"
    ) -> List[Path]:
        print(f"[TTS Generating] '{text}'")
        paths = self.speak_segmented(text, speaker_wav, language)
        for p in paths:
            play_callback(p)
        return paths

    def generate_hum(self, duration_sec=0.8, volume=0.2, pitch_semitones=0, sample_rate=24000) -> Path:
        # Simple sine wave hum
        t = np.linspace(0, duration_sec, int(sample_rate * duration_sec), endpoint=False)
        freq = 440.0 * (2.0 ** (pitch_semitones / 12.0))
        y = 0.5 * np.sin(2 * np.pi * freq * t) * volume
        out_path = self.output_dir / f"hum_{self._counter}.wav"
        if soundfile is None:
            raise RuntimeError("soundfile 모듈???�어 hum ?�성??불�?")
        soundfile.write(str(out_path), y, sample_rate)
        self._counter += 1
        return out_path

    def play_hum(self, play_callback, duration_sec=0.8, volume=0.2, pitch_semitones=0, sample_rate=24000) -> Path:
        path = self.generate_hum(duration_sec, volume, pitch_semitones, sample_rate)
        play_callback(path)
        time.sleep(0.3)
        return path

    def play_with_mic_bargein(self, text, play_callback, detector, speaker_wav=None, language="ko"):
        # Simplified barge-in implementation using segmented TTS
        text = self._preprocess_text(text)
        phrases = self._split_into_phrases(text)
        
        for idx, phrase in enumerate(phrases, 1):
            if detector.has_barge_in():
                print("[Barge-in] Stopping TTS generation.")
                break
                
            out_path = self.output_dir / f"tts_bargein_{self._counter}_{idx}.mp3"
            try:
                # Use provider-specific generation
                if self.provider == "edge":
                    self._run_coro_blocking(self._generate_edge_tts(phrase, str(out_path)))
                elif self.provider == "elevenlabs":
                    self._generate_eleven_tts(phrase, str(out_path))
                elif self.provider == "supertone":
                    supra_path = out_path.with_suffix(".wav")
                    self._generate_supertone_tts(phrase, str(supra_path))
                    out_path = supra_path
                elif self.provider == "typecast":
                    self._generate_typecast_tts(phrase, str(out_path))
                else:
                    self._run_coro_blocking(self._generate_edge_tts(phrase, str(out_path)))
                
                if out_path.exists():
                    # Play immediately
                    if detector.has_barge_in():
                        print("[Barge-in] Stopping TTS playback.")
                        break
                    play_callback(out_path)
            except Exception as e:
                print(f"[TTS Error] {e}")
                
        self._counter += 1
