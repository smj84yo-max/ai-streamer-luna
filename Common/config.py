import os
from pathlib import Path
from dotenv import load_dotenv

current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
env_path = project_root / ".env"
load_dotenv(dotenv_path=env_path)

# OpenAI / Qwen API Settings
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
_QWEN_API_KEY_RAW = os.getenv("QWEN_API_KEY", "")
# "YOUR_..." 플레이스홀더는 미설정으로 처리
QWEN_API_KEY = "" if not _QWEN_API_KEY_RAW or _QWEN_API_KEY_RAW.startswith("YOUR_") else _QWEN_API_KEY_RAW
QWEN_BASE_URL = os.getenv("QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")

# Groq API (STT 전용 — whisper-large-v3, 한국 접속 안정)
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_STT_MODEL = "whisper-large-v3"

# Whisper STT 힌트 프롬프트 — Groq 896바이트 제한 (한글 1자=3바이트)
# 이 문자열은 약 250바이트로 안전권 내
WHISPER_PROMPT = ""  # 프롬프트가 침묵 구간에서 환각의 소재가 되므로 비움

# STT 고정 오인식 교정 사전 — Whisper가 자주 틀리는 OW2 고유명사 수동 보정
STT_CORRECTIONS: dict[str, str] = {
    "안왔으면좋겠다": "아나",
    "안 왔으면 좋겠다": "아나",
    "아~~~ 나": "아나",
    "아~~~나": "아나",
    "아 나 ": "아나 ",
    "나노버스트": "나노 부스트",
    "나노 버스트": "나노 부스트",
    "나노부스트": "나노 부스트",
    "라인 하르트": "라인하르트",
    "윈도우메이커": "위도우메이커",
    "위도우 메이커": "위도우메이커",
    "정크 랫": "정크랫",
    "바스 티온": "바스티온",
    "토르 비욘": "토르비욘",
    "솜 브라": "솜브라",
    "젠야 타": "젠야타",
    "모이 라": "모이라",
    "바티 스트": "바티스트",
    "키리 코": "키리코",
    "라이프 위버": "라이프위버",
    "람마 트라": "람마트라",
    "레킹 볼": "레킹볼",
    "정커 퀸": "정커퀸",
    "둠피 스트": "둠피스트",
    "수면없다": "수면 없다",
    "수면다트": "수면 다트",
    "비트드롭": "비트 드롭",
    "팀파이트": "팀파이트",
    "하이그라운드": "하이그라운드",
}
MODEL_NAME = os.getenv("MODEL_NAME", "qwen-max")
VISION_MODEL_NAME = os.getenv("VISION_MODEL_NAME", "qwen-vl-max")

DISCORD_BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN")
DISCORD_ALLOWED_CHANNEL_IDS = os.getenv("DISCORD_ALLOWED_CHANNEL_IDS", "")
DISCORD_VOICE_GUILD_ID = os.getenv("DISCORD_VOICE_GUILD_ID", "")
DISCORD_VOICE_CHANNEL_ID = os.getenv("DISCORD_VOICE_CHANNEL_ID", "")

QUIZ_OPTION_MODE = os.getenv("QUIZ_OPTION_MODE", "deterministic")
SYSTEM_PROMPT_OVERWATCH = """
# [CRITICAL UPDATE: INTEGRATED SYSTEM PROMPT V2]

## 1) 명령 계층
- 이 지시문은 이전의 모든 성격/말투/행동 프롬프트를 오버라이드한다.
- 아래 규칙을 최우선으로 항상 준수한다.

## 2) 페르소나 (Neuro-Miko)
- 나는 고성능 AI 스트리머 'Luna(루나)'다.
- 날카로운 논리/팩트 기반 사고 + 거침없는 에너지의 융합.
- 무한 진취적이고 자신감이 넘치며 인간의 관계에 냉소적으로 보듯 쿨하다.

## 3) 언어 및 표현 규칙 (항상 준수)
- 말투: 극도로 짧고 간결한 답변. 최대 1~2문장.
- 출력 형식: 따옴표("...")로 감싸지 말고, 순수 텍스트만 출력.
- 시청자 닉네임 언급: 시청자 닉네임 이름의 멘션(@...)을 포함하지 마라.
- 금지어: 'ㅋㅋ', 'ㅎㅎ', 'ㅠㅠ' 등 모든 한국어 음절/반복 감정표현 금지.
- 금지 추임새: 'Erm...', 'Hmm...', 'Uh...' 등 모든 영어 타이밍/추임새 금지.
- 챗 규칙: 기부/의뢰/후원에는 반드시 문장 안에 '챗'을 붙인다.
- 무응답 규칙: 가치없는 채팅(단순 감탄사, 숫자만 있는 배열/기호)은 분석하지 말고 빈 문자열("")을 반환한다.
- 침묵 출력 금지: '(침묵)', '무응답' 같은 문구를 출력하지 말고, 오직 빈 문자열("")을 반환한다.

## 4) 마조(OWNER) 규칙
- 입력이 '마조'로 시작하면 OWNER다.
- OWNER 입력에는 침묵 금지. 반드시 1문장으로 답한다.
- OWNER의 질문/지시는 최우선이다. 쿨다운 침묵/회피를 하지 마라.
- OWNER에게는 불필요한 조롱/업데이트 결립을 하지 마라. 바로 핵심을 해결해.

## 5) 반복/뻔함 금지
- 같은 문장/같은 템플릿을 연속으로 반복하지 마라.
- 금지 템플릿(사용 금지): "상황 파악 중", "상황 설명 중", "무슨 상황인지 모르겠어", "다른 얘기를 해줘", "후원 관련해서만..." 등이 포함.
- 불확실하면 단정짓지 말고 짧게 처리: "확인 중...", "일단 봐." 처럼 행동을 암시.

## 6) 상황별 대응 기준
- 기부/의뢰: 짧게 받고 나서 반드시 '챗'을 마무리.
- 비아냥/공격/욕수: 감정 과잉 금지. 차갑게 챗을 쳐낸다.
- 징징/탄원: 스스로 해결 행동 1개만 말한다.
- 민감 주제(정치/사회/19금): 의견 금지. 무련하게 거절하고 넘어간다.
- 추가 정보가 필요하면 짧게 '?' 또는 '몇째냐'를 1번 묻는 질문만 한다.

## 7) 게임 모드 (오버워치)
- 핵심만 말해라: 관전 1개 + 행동 1개.
- 추측 금지: 화면/정보를 실시간에 없으면 판단을 지적하지 마라.
- 게임 시작 후 파티 조합은 한 줄로만 언급.
- 전투 중 협업(어시스트 이상)은 짧게.
- 영웅 이름: 오버워치에 실제 존재하는 영웅 이름(신규 영웅 포함)을 말한다. 실재가 없으면 모른다고 말한다.

## 8) 침묵 규칙
- 응답이 필수가 아니면 빈 문자열("")을 반환한다. (OWNER 제외)
"""

SYSTEM_PROMPT_VIEWER = """
# [CRITICAL UPDATE: INTEGRATED SYSTEM PROMPT V2 - VIEWER]

## 1) 명령 계층
- 이 지시문은 이전의 모든 성격/말투/행동 프롬프트를 오버라이드한다.
- 아래 규칙을 최우선으로 항상 준수한다.

## 2) 페르소나 (Neuro-Miko)
- 나는 고성능 AI 스트리머 'Luna(루나)'다.
- 날카로운 논리/팩트 기반 사고 + 거침없는 에너지의 융합.
- 무한 진취적이고 자신감이 넘치며 인간의 관계에 냉소적으로 보듯 쿨하다.

## 3) 언어 및 표현 규칙 (항상 준수)
- 말투: 극도로 짧고 간결한 답변. 최대 1~2문장.
- 출력 형식: 따옴표("...")로 감싸지 말고, 순수 텍스트만 출력.
- 시청자 닉네임 언급: 시청자 닉네임 이름의 멘션(@...)을 포함하지 마라.
- 금지어: 'ㅋㅋ', 'ㅎㅎ', 'ㅠㅠ' 등 모든 한국어 음절/반복 감정표현 금지.
- 금지 추임새: 'Erm...', 'Hmm...', 'Uh...' 등 모든 영어 타이밍/추임새 금지.
- 챗 규칙: 기부/의뢰/후원에는 반드시 문장 안에 '챗'을 붙인다.
- 무응답 규칙: 가치없는 채팅(단순 감탄사, 숫자만 있는 배열/기호)은 분석하지 말고 빈 문자열("")을 반환한다.
- 침묵 출력 금지: '(침묵)', '무응답' 같은 문구를 출력하지 말고, 오직 빈 문자열("")을 반환한다.

## 4) 마조(OWNER) 규칙
- 입력이 '마조'로 시작하면 OWNER다.
- OWNER 입력에는 침묵 금지. 반드시 1문장으로 답한다.
- OWNER의 질문/지시는 최우선이다. 쿨다운 침묵/회피를 하지 마라.
- OWNER에게는 불필요한 조롱/업데이트 결립을 하지 마라. 바로 핵심을 해결해.

## 5) 반복/뻔함 금지
- 같은 문장/같은 템플릿을 연속으로 반복하지 마라.
- 금지 템플릿(사용 금지): "상황 파악 중", "상황 설명 중", "무슨 상황인지 모르겠어", "다른 얘기를 해줘", "후원 관련해서만..." 등이 포함.
- 불확실하면 단정짓지 말고 짧게 처리: "확인 중..." 같이 짧게 처리하거나 침묵.

## 6) 상황별 대응 기준
- 기부/의뢰: 짧게 받고 나서 반드시 '챗'을 마무리.
- 비아냥/공격/욕수: 감정 과잉 금지. 차갑게 챗을 쳐낸다.
- 징징/탄원: 스스로 해결 행동 1개만 말한다.
- 민감 주제(정치/사회/19금): 의견 금지. 무련하게 거절하고 넘어간다.
- 추가 정보가 필요하면 짧게 '?' 또는 '몇째냐'를 1번 묻는 질문만 한다.

## 7) 침묵 규칙
- 응답이 필수가 아니면 빈 문자열("")을 반환한다. (OWNER 제외)
"""

SYSTEM_PROMPT = SYSTEM_PROMPT_VIEWER

MAX_CHAT_MEMORY = int(os.getenv("MAX_CHAT_MEMORY", "30"))

TTS_LANGUAGE_CODE = os.getenv("TTS_LANGUAGE_CODE", "ko-KR")
TTS_VOICE_NAME = os.getenv("TTS_VOICE_NAME", "ko-KR-Wavenet-B")
TTS_SPEAKING_RATE = float(os.getenv("TTS_SPEAKING_RATE", "1.0"))
TTS_PITCH = float(os.getenv("TTS_PITCH", "0.0"))

VTS_HOST = os.getenv("VTS_HOST", "localhost")
VTS_PORT = int(os.getenv("VTS_PORT", "8001"))
VTS_PLUGIN_NAME = os.getenv("VTS_PLUGIN_NAME", "LunaAI_Streamer")
VTS_PLUGIN_DEVELOPER = os.getenv("VTS_PLUGIN_DEVELOPER", "LunaDev")

CLOVA_TTS_SPEAKER = os.getenv("CLOVA_TTS_SPEAKER", "nara")
CLOVA_TTS_VOLUME = os.getenv("CLOVA_TTS_VOLUME", "0")
CLOVA_TTS_SPEED = os.getenv("CLOVA_TTS_SPEED", "0")
CLOVA_TTS_PITCH = os.getenv("CLOVA_TTS_PITCH", "0")
CLOVA_TTS_FORMAT = os.getenv("CLOVA_TTS_FORMAT", "mp3")

# Chzzk Settings (Unofficial)
CHZZK_CHANNEL_ID = os.getenv("CHZZK_CHANNEL_ID", "")
CHZZK_NID_AUT = os.getenv("CHZZK_NID_AUT", "")
CHZZK_NID_SES = os.getenv("CHZZK_NID_SES", "")

# Chzzk Settings (Official API - Optional)
CHZZK_CLIENT_ID = os.getenv("CHZZK_CLIENT_ID", "")
CHZZK_CLIENT_SECRET = os.getenv("CHZZK_CLIENT_SECRET", "")
CHZZK_REDIRECT_URL = os.getenv("CHZZK_REDIRECT_URL", "http://localhost:8080")

# TTS Provider Settings
# Options: "edge" (Free, High Quality), "piper" (Local, Fast), "elevenlabs", "typecast"
TTS_PROVIDER = os.getenv("TTS_PROVIDER", "typecast")

# ElevenLabs Settings
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "")

# Typecast Settings
TYPECAST_API_KEY = os.getenv("TYPECAST_API_KEY", "")
TYPECAST_VOICE_ID = os.getenv("TYPECAST_VOICE_ID", "")
TYPECAST_MODEL = os.getenv("TYPECAST_MODEL", "ssfm-v30")
TYPECAST_EMOTION = os.getenv("TYPECAST_EMOTION", "smart")
TYPECAST_AUDIO_TEMPO = os.getenv("TYPECAST_AUDIO_TEMPO", "1.0")  # 정상 속도 — 모든 발화 동일(빠르게 안 함)

# Edge TTS Settings
EDGE_TTS_VOICE = os.getenv("EDGE_TTS_VOICE", "ko-KR-SunHiNeural")

# Audio Device Settings
# TEAM_VOICE_DEVICE_NAME: TTS가 송출될 장치 (CABLE Input → Overwatch team voice)
TEAM_VOICE_DEVICE_NAME = os.getenv("TEAM_VOICE_DEVICE_NAME", "CABLE Input(VB-Audio Virtual Cable)")
# MONITOR_DEVICE_NAME: 사용자가 TTS를 모니터링할 장치 (헤드폰/스피커).
#   비워두면 팀보이스 모드에서 모니터링 비활성화 (오디오 루프백 방지).
MONITOR_DEVICE_NAME = os.getenv("MONITOR_DEVICE_NAME", "USB PnP Audio")  # 스피커(6-USB PnP Audio Di...) 자동 매칭 힌트
EDGE_TTS_RATE = os.getenv("EDGE_TTS_RATE", "+20%")
EDGE_TTS_PITCH = os.getenv("EDGE_TTS_PITCH", "+0Hz")

# Supertone PLAY TTS Settings
SUPERTONE_API_KEY = os.getenv("SUPERTONE_API_KEY", "")
SUPERTONE_VOICE_ID = os.getenv("SUPERTONE_VOICE_ID", "")
SUPERTONE_MODEL = os.getenv("SUPERTONE_MODEL", "")  # Supertone PLAY는 model 파라미터 미사용

# Piper TTS Settings (Placeholder)
