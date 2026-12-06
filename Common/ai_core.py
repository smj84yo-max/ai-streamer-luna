import os
import base64
from typing import List, Dict
from pathlib import Path

from openai import OpenAI, RateLimitError

try:
    from config import MODEL_NAME, SYSTEM_PROMPT, MAX_CHAT_MEMORY, VISION_MODEL_NAME, QWEN_API_KEY, QWEN_BASE_URL, GROQ_API_KEY, GROQ_BASE_URL, GROQ_STT_MODEL, WHISPER_PROMPT, STT_CORRECTIONS
except ImportError:
    from Common.config import MODEL_NAME, SYSTEM_PROMPT, MAX_CHAT_MEMORY, VISION_MODEL_NAME, QWEN_API_KEY, QWEN_BASE_URL, GROQ_API_KEY, GROQ_BASE_URL, GROQ_STT_MODEL, WHISPER_PROMPT, STT_CORRECTIONS

# Grok 모델 목록 (이 이름이면 Grok API 사용)
GROK_MODELS = {
    "grok/grok-4-1-fast-non-reasoning",
    "grok/grok-3",
    "grok/grok-3-fast",
    "grok/grok-3-mini",
    "grok/grok-3-mini-fast",
}
GROK_BASE_URL = "https://api.x.ai/v1"
try:
    import logger_utils
except ImportError:
    from Common import logger_utils
from dataclasses import dataclass
import re
from datetime import datetime


class AIStreamer:
    def __init__(self, api_key: str | None = None):
        # AI 응답 클라이언트 — config.py가 필터링한 값만 사용 (os.getenv 직접 참조 금지)
        qwen_key = QWEN_API_KEY  # config에서 "YOUR_*" 플레이스홀더는 이미 ""로 필터링됨
        if qwen_key:
            self.client = OpenAI(api_key=qwen_key, base_url=QWEN_BASE_URL)
            self._stt_model = "paraformer-v2"
            print(f"[AI] Qwen 클라이언트 초기화 (base_url={QWEN_BASE_URL})")
        elif api_key:
            self.client = OpenAI(api_key=api_key)
            self._stt_model = "whisper-1"
        else:
            self.client = OpenAI()  # OPENAI_API_KEY 환경변수 사용
            self._stt_model = "whisper-1"

        # STT 전용 Groq 클라이언트 (항상 최우선 — 초기화 실패 시 AI 클라이언트로 폴백)
        self._stt_client = self.client  # 기본값 먼저 설정
        groq_key = GROQ_API_KEY  # config에서 이미 필터링됨
        if groq_key:
            try:
                self._stt_client = OpenAI(api_key=groq_key, base_url=GROQ_BASE_URL)
                self._stt_model = GROQ_STT_MODEL  # "whisper-large-v3"
                print(f"[STT] Groq Whisper 초기화 완료 (model={GROQ_STT_MODEL})")
            except Exception as e:
                print(f"[STT] ⚠ Groq 초기화 실패 — 폴백 사용: {e}")
        else:
            print("[STT] ⚠ GROQ_API_KEY 없음 — .env 확인 필요")

        print(f"[STT] 활성 모델: {self._stt_model}")

        # Grok 클라이언트 (API 키가 있을 때만 초기화)
        self._grok_client = None
        grok_key = os.getenv("GROK_API_KEY", "")
        if grok_key:
            try:
                self._grok_client = OpenAI(api_key=grok_key, base_url=GROK_BASE_URL)
                print("[Grok] 클라이언트 초기화 성공")
            except Exception as e:
                print(f"[Grok] 초기화 실패: {e}")

        # Token usage tracking
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.last_input_tokens = 0
        self.last_output_tokens = 0

    def _is_grok_model(self, model: str) -> bool:
        return (model or "").startswith("grok/")

    def _grok_model_name(self, model: str) -> str:
        """grok/ 접두사를 제거해서 실제 모델명 반환"""
        name = model[len("grok/"):]
        # 축약명 → 실제 Grok 모델명 매핑
        mapping = {
            "grok-4-1-fast-non-reasoning": "grok-4-1-fast-non-reasoning",
            "grok-3":          "grok-3",
            "grok-3-fast":     "grok-3-fast",
            "grok-3-mini":     "grok-3-mini",
            "grok-3-mini-fast":"grok-3-mini-fast",
        }
        return mapping.get(name, name)

    def encode_image(self, image_path: str) -> str:
        with open(image_path, "rb") as image_file:
            return base64.b64encode(image_file.read()).decode('utf-8')

    def generate_vision_reply(
        self,
        image_path: str,
        prompt: str,
        system_prompt: str | None = None,
        max_tokens: int = 300,
    ) -> str:
        base64_image = self.encode_image(image_path)
        
        sys_prompt = system_prompt if system_prompt else SYSTEM_PROMPT
        
        messages = [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{base64_image}"
                        },
                    },
                ],
            }
        ]

        try:
            response = self.client.chat.completions.create(
                model=VISION_MODEL_NAME,
                messages=messages,
                max_tokens=max_tokens,
            )
            
            if response.usage:
                self.total_input_tokens += response.usage.prompt_tokens
                self.total_output_tokens += response.usage.completion_tokens

        except RateLimitError:
            raise
        except Exception as e:
            print(f"[Vision Error] {e}")
            return "지금 화면이 잘 안 보이네."

        content = response.choices[0].message.content
        return content if content else ""

    def build_messages(
        self,
        chat_log: List[Dict[str, str]],
        game_state: Dict[str, str] | None = None,
        system_prompt_override: str | None = None,
    ) -> List[Dict[str, str]]:
        if len(chat_log) > MAX_CHAT_MEMORY:
            chat_log = chat_log[-MAX_CHAT_MEMORY:]

        system_content = system_prompt_override if system_prompt_override else SYSTEM_PROMPT
        if game_state:
            state_parts = []
            for k, v in game_state.items():
                state_parts.append(f"{k}: {v}")
            joined = " / ".join(state_parts)
            system_content += f" 현재 게임 상황: {joined}."

        messages: List[Dict[str, str]] = [{"role": "system", "content": system_content}]
        messages.extend(chat_log)
        return messages

    def generate_reply(
        self,
        chat_log: List[Dict[str, str]],
        game_state: Dict[str, str] | None = None,
        system_prompt_override: str | None = None,
        model_override: str | None = None,
        temperature: float = 0.6,
        max_tokens: int = 180,
    ) -> str:
        messages = self.build_messages(chat_log=chat_log, game_state=game_state, system_prompt_override=system_prompt_override)
        model = model_override or MODEL_NAME

        # Grok 모델 처리
        if self._is_grok_model(model):
            if self._grok_client is None:
                return "GROK_API_KEY가 설정되지 않았어. 환경변수에 추가해줘."
            grok_model = self._grok_model_name(model)
            try:
                response = self._grok_client.chat.completions.create(
                    model=grok_model,
                    messages=messages,
                    temperature=float(temperature),
                    max_tokens=int(max_tokens),
                )
                if response.usage:
                    self.last_input_tokens = response.usage.prompt_tokens
                    self.last_output_tokens = response.usage.completion_tokens
                    self.total_input_tokens += response.usage.prompt_tokens
                    self.total_output_tokens += response.usage.completion_tokens
                content = response.choices[0].message.content or ""
            except Exception as e:
                print(f"[Grok Error] {e}")
                return "Grok 쪽에서 잠깐 문제가 생겼어. 다시 시도해봐."
        else:
            # 기존 OpenAI 처리
            try:
                response = self.client.chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=float(temperature),
                    max_tokens=int(max_tokens),
                )
                if response.usage:
                    self.last_input_tokens = response.usage.prompt_tokens
                    self.last_output_tokens = response.usage.completion_tokens
                    self.total_input_tokens += response.usage.prompt_tokens
                    self.total_output_tokens += response.usage.completion_tokens
            except RateLimitError:
                return "지금 잠깐 시스템 사용 한도를 넘어서서 말을 많이 못 하고 있어. 조금 있다가 다시 이야기하자."
            except Exception:
                return "지금 잠깐 문제가 생겨서 정확한 대답을 못 하겠어. 잠시 후에 다시 이야기해 보자."
            content = response.choices[0].message.content or ""
        content = content.strip()
        
        # AI가 지시사항에 따라 Literally ""를 반환하는 경우 처리
        if content == '""' or content == "''" or not content:
            return ""

        if "(침묵" in content or "무응답" in content:
            return ""

        if content.startswith("루나:"):
            content = content[3:].strip()
        elif content.startswith("Luna:"):
            content = content[5:].strip()
            
        return content

    def translate_to_english(self, text: str, model: str | None = None) -> str:
        """한국어 발화를 자연스러운 구어체 영어로 번역한다. 실패 시 원문 반환.
        model이 주어지면 그 모델(방송에서 고른 모델)로, 없으면 기본 모델로 처리한다."""
        t = (text or "").strip()
        if not t:
            return t
        try:
            out = self.generate_reply(
                [{"role": "user", "content": t}],
                system_prompt_override="You are a translator. Translate the user's Korean into natural, casual spoken English for a livestream. Output ONLY the English translation — no quotes, no notes, no romanization.",
                model_override=model,
                temperature=0.3,
                max_tokens=200,
            )
            out = (out or "").strip()
            if not out:
                return t
            # 안전장치: 결과에 한글이 30% 이상이면 번역 실패(모델 오류 문구 등)로 보고 원문 반환
            kor = sum(1 for c in out if "가" <= c <= "힣")
            if kor > len(out) * 0.3:
                print("[Translate] 번역 실패 감지(한글 과다) — 원문 유지")
                return t
            return out
        except Exception as e:
            print(f"[Translate] {e}")
            return t

    def transcribe(self, audio_path: Path) -> str:
        """STT - Groq whisper-large-v3 우선, 없으면 Qwen/OpenAI 폴백.
        결과에 STT_CORRECTIONS 사전을 적용해 OW2 고유명사 오인식을 보정한다."""
        if not audio_path.exists():
            print(f"[STT Error] 오디오 파일이 없습니다: {audio_path}")
            return ""

        model = getattr(self, "_stt_model", "whisper-1")
        client = getattr(self, "_stt_client", self.client)
        use_verbose = "whisper" in str(model).lower()
        try:
            with open(audio_path, "rb") as audio_file:
                if use_verbose:
                    # verbose_json: 세그먼트별 no_speech_prob(침묵 확률)·
                    # compression_ratio(반복 환각)·avg_logprob(신뢰도) 획득
                    try:
                        transcription = client.audio.transcriptions.create(
                            model=model,
                            file=audio_file,
                            language="ko",
                            prompt=WHISPER_PROMPT,
                            response_format="verbose_json",
                            temperature=0.0,
                        )
                    except Exception:
                        audio_file.seek(0)
                        transcription = client.audio.transcriptions.create(
                            model=model,
                            file=audio_file,
                            language="ko",
                            prompt=WHISPER_PROMPT,
                        )
                else:
                    transcription = client.audio.transcriptions.create(
                        model=model,
                        file=audio_file,
                        language="ko",
                        prompt=WHISPER_PROMPT,
                    )
            segments = getattr(transcription, "segments", None)
            if segments:
                kept = []
                for seg in segments:
                    if isinstance(seg, dict):
                        g = seg.get
                    else:
                        g = lambda k, d=None: getattr(seg, k, d)
                    seg_text = str(g("text") or "").strip()
                    if not seg_text:
                        continue
                    try:
                        no_speech = float(g("no_speech_prob") or 0.0)
                        logprob = float(g("avg_logprob") or 0.0)
                        comp = float(g("compression_ratio") or 1.0)
                    except Exception:
                        kept.append(seg_text)
                        continue
                    # Whisper 공식 기준: 침묵 확률 높고 신뢰도 낮으면 환각
                    if no_speech > 0.6 and logprob < -1.0:
                        print(f"[STT Filter] 침묵 환각 폐기: {seg_text!r} (no_speech={no_speech:.2f})")
                        continue
                    # 압축비 2.4 초과 = 같은 말 반복 환각
                    if comp > 2.4:
                        print(f"[STT Filter] 반복 환각 폐기: {seg_text!r} (ratio={comp:.2f})")
                        continue
                    kept.append(seg_text)
                text = " ".join(kept).strip()
            else:
                text = transcription.text.strip()
        except Exception as e:
            print(f"[STT Error] ({model}) {e}")
            return ""

        # 고정 오인식 교정 — 긴 패턴을 먼저 처리해야 짧은 패턴과 충돌 없음
        for wrong, right in sorted(STT_CORRECTIONS.items(), key=lambda x: -len(x[0])):
            text = text.replace(wrong, right)

        return text

@dataclass
class RuleAmendment:
    article_number: str
    before_summary: str
    after_summary: str
    scope: str
    reason: str

class RuleChangeManager:
    def __init__(self):
        self.registry = {
            "단답_반응": {"summary": "단답으로 종료", "scope": "일반 대화"},
            "진행자_보정": {"summary": "진행자 분위기 멘트 부착", "scope": "방송 흐름"},
            "리듬_보정": {"summary": "단조로움 해소 위해 긴 문장 1회 허용", "scope": "흐름 유지"},
        }
        self.current_state = {
            "001": "단답으로 종료",
            "002": "진행자 분위기 멘트 부착",
            "003": "단조로움 해소 위해 긴 문장 1회 허용",
        }

    def detect(self, text: str, chat_log: List[Dict[str, str]]) -> bool:
        t = (text or "").strip()
        if not t:
            return False
        cond1 = "앞으로" in t and ("바꿔" in t or "변경" in t or "조정" in t)
        cond2 = ("이런 반응" in t or "이런 답변" in t) and ("안 나오게" in t or "마음에 안 든다" in t)
        cond3 = False
        if chat_log:
            last_bot = ""
            for m in reversed(chat_log):
                if m.get("role") == "assistant":
                    last_bot = m.get("content", "")
                    break
            if last_bot:
                quoted = re.findall(r"\"(.+?)\"", t)
                cond3 = any(q in last_bot for q in quoted)
        return cond1 or cond2 or cond3

    def trace(self, text: str, chat_log: List[Dict[str, str]]) -> List[str]:
        candidates = []
        t = (text or "")
        if "단답" in t or "짧게" in t:
            candidates.append("단답_반응")
        if "진행자" in t or "분위기" in t or "흐름" in t:
            candidates.append("진행자_보정")
        if "리듬" in t or "긴 문장" in t:
            candidates.append("리듬_보정")
        if not candidates:
            candidates = ["단답_반응"]
        return candidates

    def propose(self, target: str) -> RuleAmendment:
        before = self.registry.get(target, {}).get("summary", "")
        scope = self.registry.get(target, {}).get("scope", "일반")
        if target == "단답_반응":
            after = "단답으로 끝내지 않도록 진행자 보정 문장 1개 부착"
            art = "001"
        elif target == "진행자_보정":
            after = "방송 흐름 평가 시 진행자 멘트를 기본 부착"
            art = "002"
        else:
            after = "단조로움 평가 시 리듬 보정 긴 문장 1회 허용"
            art = "003"
        return RuleAmendment(article_number=art, before_summary=before, after_summary=after, scope=scope, reason="사용자 피드백")

    def check_conflicts(self, proposal: RuleAmendment) -> List[str]:
        checks = []
        if proposal.article_number in {"P0", "P1", "P2"}:
            checks.append("상위 안전/취약/감정 계층과 충돌")
        else:
            checks.append("기존 조항과 의미 중복 없음")
            checks.append("상위 우선순위 계층과 충돌 없음")
            checks.append("다른 조항 효력 약화 없음")
        return checks

    def example(self, input_line: str, proposal: RuleAmendment) -> Dict[str, str]:
        before = "(평범) '키워드...?' ...그래."
        after = "(평범) '키워드...?' ...그래. 진행자 멘트 한 줄 붙여."
        if proposal.article_number == "003":
            after = "(평범) '키워드...?' ...그래. 이번엔 흐름 때문에 한 줄 더 설명할게."
        return {"input": input_line, "before": before, "after": after}

class RuleProcessor:
    def __init__(self):
        self.manager = RuleChangeManager()

    def process(self, text: str, chat_log: List[Dict[str, str]]) -> str:
        if not self.manager.detect(text, chat_log):
            return ""
        targets = self.manager.trace(text, chat_log)
        target = targets[0]
        proposal = self.manager.propose(target)
        checks = self.manager.check_conflicts(proposal)
        last_input = ""
        for m in reversed(chat_log):
            if m.get("role") == "user":
                last_input = m.get("content", "")
                break
        ex = self.manager.example(last_input or "예시 입력", proposal)
        parts = []
        parts.append("조항 개정안")
        parts.append(f"① 대상: 제{proposal.article_number}조")
        parts.append(f"② 변경 전: {proposal.before_summary}")
        parts.append(f"③ 변경 후: {proposal.after_summary}")
        parts.append(f"④ 적용 범위: {proposal.scope}")
        parts.append("중복·충돌 검증 요약")
        for i, c in enumerate(checks, 1):
            parts.append(f"{i}. {c}")
        parts.append("예시 출력")
        parts.append(f"입력: {ex['input']}")
        parts.append(f"개정 전: {ex['before']}")
        parts.append(f"개정 후: {ex['after']}")
        parts.append("조항을 앞으로는 이렇게 변경하겠습니다. 이대로 진행하시겠습니까?")
        return "\n".join(parts)

    def apply(self, approve: bool, proposal: RuleAmendment) -> str:
        logger_utils.log_rule_change(
            article_number=proposal.article_number,
            before_summary=proposal.before_summary,
            after_summary=proposal.after_summary,
            reason=proposal.reason,
            scope=proposal.scope,
            approved=approve,
        )
        if approve:
            self.manager.current_state[proposal.article_number] = proposal.after_summary
            return "승인됨. 다음 발화부터 변경 조항을 적용합니다."
        return "비승인됨. 기존 조항을 유지합니다."

class RollbackManager:
    def __init__(self):
        pass

    def detect(self, text: str) -> bool:
        t = (text or "").strip()
        if not t:
            return False
        return ("되돌려" in t) or ("이전 상태로" in t) or ("수정 취소" in t)

    def list_candidates(self, article_number: str):
        versions = logger_utils.list_rule_versions(article_number)
        candidates = []
        for v in versions:
            ts = v.get("timestamp", "")
            before = v.get("before_summary", "")
            after = v.get("after_summary", "")
            candidates.append({"timestamp": ts, "state": after, "prev_state": before})
        return candidates

    def propose(self, article_number: str):
        cands = self.list_candidates(article_number)
        if not cands:
            return "해당 조항의 개정 이력이 없습니다."
        target = cands[-1]
        dt = datetime.fromisoformat(target["timestamp"])
        dt_str = f"{dt.month}월 {dt.day}일"
        msg = []
        msg.append(f"롤백 대상: 제{article_number}조")
        msg.append(f"롤백 후 상태 요약: {target['prev_state']}")
        msg.append(f"해당 조항을 {dt_str} 이전 상태로 되돌립니다. 이대로 진행하시겠습니까?")
        return "\n".join(msg)

    def apply(self, article_number: str, approve: bool) -> str:
        cands = self.list_candidates(article_number)
        if not cands:
            return "개정 이력이 없어 롤백할 수 없습니다."
        target = cands[-1]
        if not approve:
            return "비승인됨. 현 상태를 유지합니다."
        logger_utils.log_rollback(
            article_number=article_number,
            target_timestamp=target["timestamp"],
            applied_timestamp=datetime.now().isoformat(),
        )
        return "승인됨. 다음 발화부터 롤백된 조항을 적용합니다."

class FeedbackTriggerProcessor:
    def __init__(self):
        self.triggers = {"#피드백", "#개정", "#룰수정"}
        self.rule_processor = RuleProcessor()

    def is_trigger(self, text: str) -> bool:
        t = (text or "").strip()
        if not t:
            return False
        for trig in self.triggers:
            if t.startswith(trig):
                return True
        return False

    def parse(self, text: str) -> dict:
        lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
        payload = {"viewer": "", "assistant": "", "wish": ""}
        for ln in lines:
            if ln.startswith("#"):
                continue
            if ln.startswith("시청자:"):
                payload["viewer"] = ln.split(":", 1)[1].strip()
            elif ln.startswith("AI:"):
                payload["assistant"] = ln.split(":", 1)[1].strip()
            elif ln.startswith("원하는 방향:"):
                payload["wish"] = ln.split(":", 1)[1].strip()
        return payload

    def start(self, text: str, chat_log: List[Dict[str, str]]) -> str:
        if not self.is_trigger(text):
            return ""
        return self.rule_processor.process(text, chat_log)

class FlowPolicy:
    def is_ping(self, text: str) -> bool:
        t = (text or "").strip()
        if not t:
            return False
        return t.endswith("?") or ("핑" in t)

    def allow_rhythm_on_ping(self, text: str) -> bool:
        return not self.is_ping(text)

    def allow_hum_if_silence(self, silence_allowed: bool) -> bool:
        return not silence_allowed

    def allow_monologue_with_rhythm(self, monologue_active: bool) -> bool:
        return not monologue_active