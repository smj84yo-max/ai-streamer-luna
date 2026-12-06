import os
import time
from openai import OpenAI, RateLimitError, AuthenticationError, APIError

try:
    from config import QWEN_API_KEY, QWEN_BASE_URL
except ImportError:
    from Common.config import QWEN_API_KEY, QWEN_BASE_URL

# DashScope OpenAI 호환 클라이언트
try:
    client = OpenAI(
        api_key=QWEN_API_KEY,
        base_url=QWEN_BASE_URL,  # https://dashscope.aliyuncs.com/compatible-mode/v1
    )
except Exception as e:
    print(f"[STT Init Error] DashScope Client 초기화 실패: {e}")
    client = None

# 쿼터 초과 시 10분간 호출 차단
_quota_exceeded_at: float = 0.0
_QUOTA_COOLDOWN_SECS = 600


def transcribe_audio(file_path: str) -> str:
    """
    DashScope Paraformer-v2 모델로 오디오 파일을 텍스트로 변환합니다.
    """
    global _quota_exceeded_at

    if not os.path.exists(file_path):
        print(f"[STT Warning] 파일이 존재하지 않습니다: {file_path}")
        return ""

    if not client:
        print("[STT Error] DashScope Client가 초기화되지 않았습니다.")
        return ""

    # 쿼터 초과 쿨다운 중이면 스킵
    if _quota_exceeded_at > 0:
        remaining = int(_QUOTA_COOLDOWN_SECS - (time.time() - _quota_exceeded_at))
        if remaining > 0:
            print(f"[STT Skip] 쿼터 초과 상태 — {remaining}초 후 재시도")
            return ""
        _quota_exceeded_at = 0.0

    try:
        with open(file_path, "rb") as audio_file:
            transcript = client.audio.transcriptions.create(
                model="paraformer-v2",
                file=audio_file,
                language="ko",
            )
        return transcript.text

    except RateLimitError as e:
        _quota_exceeded_at = time.time()
        print(f"[STT Error] 쿼터 초과 — {_QUOTA_COOLDOWN_SECS // 60}분간 STT 비활성화. ({e})")
        return ""

    except AuthenticationError as e:
        print(f"[STT Error] API 키 오류 — .env의 QWEN_API_KEY를 확인하세요. ({e})")
        return ""

    except APIError as e:
        print(f"[STT Error] DashScope API 오류: {e}")
        return ""

    except Exception as e:
        print(f"[STT Error] 예외 발생: {e}")
        return ""
