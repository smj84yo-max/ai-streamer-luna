from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Optional

import requests


def _normalize_tts_verified_text(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return ""
    t = t.strip("\ufeff").strip()
    t = t.strip("`")
    if (t.startswith('"') and t.endswith('"')) or (t.startswith("'") and t.endswith("'")):
        t = t[1:-1].strip()
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _needs_retry_fix(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    if re.search(r"\b어\s*\?", t):
        return True
    if re.search(r"어,\s*(게|가|를|은|는|도|만|에|에서|로|으로|랑|과|와)\b", t):
        return True
    if re.search(r"\.\.\.\s*어,\s*(게|가|를|은|는|도|만)\b", t):
        return True
    return False


@dataclass(frozen=True)
class OpenAICompatConfig:
    base_url: str
    api_key: str
    model: str
    timeout_s: float = 12.0


class OpenAICompatChat:
    def __init__(self, cfg: OpenAICompatConfig):
        self.cfg = cfg

    def chat(self, *, system: str, user: str, temperature: float = 0.2) -> str:
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.cfg.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": float(temperature),
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.cfg.api_key}",
            "User-Agent": "ai_streamer/tts_verify",
        }
        resp = requests.post(url, json=payload, headers=headers, timeout=self.cfg.timeout_s)
        if resp.status_code >= 400:
            raise RuntimeError(f"http {resp.status_code}: {resp.text[:400]}")
        data = resp.json()
        try:
            out = data["choices"][0]["message"]["content"]
        except Exception:
            out = ""
        out = _normalize_tts_verified_text(out)
        if not out:
            raise RuntimeError("empty response")
        return out


class TTSTextVerifier:
    def __init__(self, *, client: OpenAICompatChat, cache_max: int = 500):
        self._client = client
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, str]] = {}
        self._order = deque()
        self._cache_max = int(cache_max)

    def fix_with_meta(self, text: str) -> tuple[str, bool, str]:
        src = (text or "").strip()
        if not src:
            return "", False, ""

        key = hashlib.sha1(src.encode("utf-8")).hexdigest()
        now = time.time()

        with self._lock:
            cached = self._cache.get(key)
            if cached:
                return cached[1], (cached[1] != src), "cache"

        system = (
            "너는 한국어 문장 교정기다. 입력 문장을 자연스럽게 고쳐라. "
            "말투/의도/뉘앙스/문장 길이는 최대한 유지하고, 의미를 추가하거나 빼지 마라. "
            "이미 자연스러우면 원문을 그대로 출력하라. "
            "출력은 오직 수정된 문장만, 따옴표/설명/목록 없이."
        )
        user = f"문장이 좀 이상한데 맞는 문장으로 수정해서 알려줘.\n\n{src}"

        fixed = src
        reason = "ok"
        try:
            fixed = self._client.chat(system=system, user=user, temperature=0.2)
            fixed = _normalize_tts_verified_text(fixed) or src
            if _needs_retry_fix(fixed):
                user2 = (
                    "아래 문장에서 발음/문장 구조가 어색한 부분을 반드시 고쳐. "
                    "특히 '어?' 남발 금지, 그리고 '어, 게/어, 가/어, 를'처럼 '어,' 다음에 조사/의존명사가 바로 오면 제거하거나 자연스럽게 바꿔. "
                    "출력은 수정된 문장만.\n\n"
                    + src
                )
                fixed2 = self._client.chat(system=system, user=user2, temperature=0.2)
                fixed2 = _normalize_tts_verified_text(fixed2) or fixed
                fixed = fixed2
                reason = "retry"
        except Exception:
            fixed = src
            reason = "fail"

        with self._lock:
            self._cache[key] = (now, fixed)
            self._order.append(key)
            while len(self._order) > self._cache_max:
                old = self._order.popleft()
                if old != key:
                    self._cache.pop(old, None)

        return fixed, (fixed != src), reason

    def fix(self, text: str) -> str:
        return self.fix_with_meta(text)[0]

    def dialogue_verify_with_meta(
        self,
        *,
        other_utterance: str,
        draft: str,
        tone_hint: str = "",
        min_sentences: int = 3,
        max_sentences: int = 5,
    ) -> tuple[str, bool, str]:
        other = (other_utterance or "").strip()
        src = (draft or "").strip()
        if not src:
            return "", False, ""

        key_src = f"DUO|{min_sentences}|{max_sentences}|{other}|{src}"
        key = hashlib.sha1(key_src.encode("utf-8")).hexdigest()
        now = time.time()

        with self._lock:
            cached = self._cache.get(key)
            if cached:
                return cached[1], (cached[1] != src), "cache"

        tone = (tone_hint or "").strip()
        tone_line = f"톤 유지: {tone}. " if tone else ""

        system = (
            "너는 한국어 대화 교정/검증자다. 아래 대화 문맥을 보고 답변 초안을 검증/수정한다. "
            + "문법/자연스러운 표현/발음상 어색함을 고치되, 화자의 캐릭터 톤은 유지한다. "
            + tone_line
            + "상대 발화에 대한 반응이 되도록 문맥을 반드시 반영한다. "
            + f"출력은 {min_sentences}~{max_sentences}문장. "
            + "보고서/설명문/훈계체 금지. "
            + "'어?','어, 게/어, 가/어, 를' 같은 어색한 끊김/남발 금지. "
            + "출력은 수정된 답변만, 따옴표/설명/목록 없이."
        )
        user = (
            f"[상대 발화]\n{other}\n\n"
            f"[내 답변 초안]\n{src}\n\n"
            "초안을 문맥에 맞게 자연스럽게 다듬어 출력해."
        )

        fixed = src
        reason = "ok"
        try:
            fixed = self._client.chat(system=system, user=user, temperature=0.2)
            fixed = _normalize_tts_verified_text(fixed) or src
            if _needs_retry_fix(fixed):
                fixed2 = self._client.chat(
                    system=system,
                    user=(
                        "다시. 발음/문장 구조가 어색한 부분을 반드시 고쳐. "
                        f"{min_sentences}~{max_sentences}문장 유지.\n\n"
                        + user
                    ),
                    temperature=0.2,
                )
                fixed2 = _normalize_tts_verified_text(fixed2) or fixed
                fixed = fixed2
                reason = "retry"
        except Exception:
            fixed = src
            reason = "fail"

        with self._lock:
            self._cache[key] = (now, fixed)
            self._order.append(key)
            while len(self._order) > self._cache_max:
                old = self._order.popleft()
                if old != key:
                    self._cache.pop(old, None)

        return fixed, (fixed != src), reason

    def is_semantic_duplicate(self, *, candidate: str, recent: list[str]) -> bool:
        cand = (candidate or "").strip()
        pool = [str(x or "").strip() for x in (recent or []) if str(x or "").strip()]
        if not cand or not pool:
            return False

        key_src = "DUP|" + cand + "|" + "\n".join(pool[:14])
        key = hashlib.sha1(key_src.encode("utf-8")).hexdigest()
        with self._lock:
            cached = self._cache.get(key)
            if cached:
                return bool(str(cached[1]).strip().upper() == "YES")

        system = (
            "너는 중복/의미 반복 판별기다. "
            "과거 발화 목록과 후보 발화를 비교한다. "
            "단어가 달라도 의미가 사실상 같으면 YES, 충분히 다르면 NO. "
            "출력은 YES 또는 NO만."
        )
        user = "[과거 발화]\n" + "\n".join([f"- {x}" for x in pool[:14]]) + f"\n\n[후보]\n{cand}\n\nYES/NO만 출력."

        ans = "NO"
        try:
            ans = self._client.chat(system=system, user=user, temperature=0.0)
            ans = _normalize_tts_verified_text(ans).upper()
            if ans.startswith("YES"):
                ans = "YES"
            else:
                ans = "NO"
        except Exception:
            ans = "NO"

        with self._lock:
            self._cache[key] = (time.time(), ans)
            self._order.append(key)
            while len(self._order) > self._cache_max:
                old = self._order.popleft()
                if old != key:
                    self._cache.pop(old, None)

        return ans == "YES"


def build_openai_tts_text_verifier(*, model: str) -> Optional[TTSTextVerifier]:
    api_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if not api_key:
        return None
    base_url = (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").strip()
    cfg = OpenAICompatConfig(base_url=base_url, api_key=api_key, model=model)
    return TTSTextVerifier(client=OpenAICompatChat(cfg))
