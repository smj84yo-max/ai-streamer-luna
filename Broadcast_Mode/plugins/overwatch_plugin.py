
import time
import random
import json
import re
from typing import Dict, Any, List, Optional
from Common.game_plugin import GamePlugin
from Common.config import MODEL_NAME
from Broadcast_Mode.plugins.overwatch_hunsus import HUNSUS

class OverwatchPlugin(GamePlugin):
    def __init__(self):
        self.running = False
        self.heat_level = 1  # 1-5
        self.last_coach_time = 0
        self.last_game_state = "unknown"
        self.next_interval = 20 # Initial interval
        self.history: List[str] = [] # Recent advice tags
        self.suppress_logs = False
        self.external_state: Optional[str] = None
        self.external_event: Optional[str] = None
        
        # Cooldowns: id -> timestamp (when it becomes available)
        self.hunsu_cooldowns = {}
        self.preset_cooldown_duration = 20 * 60  # 20 minutes
        
        # Politics / Fight Mode
        self.is_fighting = False
        self.fight_trigger_count = 0
        self.fight_cooldown = 0
        self.last_fight_time = 0

        self.politics_reply_cooldowns = {}
        self.politics_reply_cooldown_duration = 20 * 60
        
        self.callback_obs = None
        self.callback_speech = None
        
        from Common.ai_core import AIStreamer
        self.ai = AIStreamer()

    def get_name(self) -> str:
        return "오버워치 코치 (루나)"

    def set_log_suppressed(self, val: bool):
        self.suppress_logs = bool(val)

    def _log(self, msg: str):
        if not self.suppress_logs:
            print(msg)

    def set_external_status(self, state: Optional[str], event: Optional[str]):
        self.external_state = state
        self.external_event = event

    def is_running(self) -> bool:
        return self.running

    def start(self):
        self.running = True
        self.heat_level = 1
        self.history = []
        self.last_coach_time = time.time()
        self.next_interval = 20
        self.is_fighting = False
        self.fight_trigger_count = 0
        self._log(f"[{self.get_name()}] 시작됨. Heat Level: {self.heat_level}")

    def stop(self):
        self.running = False
        self.is_fighting = False
        self._log(f"[{self.get_name()}] 중지됨.")

    def stop_fight(self):
        """싸움 중지 (외부 호출용)"""
        if self.is_fighting:
            self.is_fighting = False
            self.fight_trigger_count = 0
            self._log(f"[{self.get_name()}] 싸움 강제 중지됨. 쿨타임 시작.")

    def on_chat_message(self, message: str):
        """팀 채팅/보이스 텍스트 감지 시 호출"""
        if not self.running:
            return

        # 1. 정치질 감지 로직 (키워드/패턴)
        is_politics = self.detect_politics(message)
        
        if is_politics:
            # 중지 상태에서도 3회 누적 시 재발동
            if not self.is_fighting:
                self.fight_trigger_count += 1
                self._log(f"[{self.get_name()}] 정치질 감지됨 ({self.fight_trigger_count}/3)")
                
                if self.fight_trigger_count >= 3:
                    self.is_fighting = True
                    self.fight_trigger_count = 0
                    self._log(f"[{self.get_name()}] 정치질 모드 재발동!")
            
            if self.is_fighting:
                # 즉시 대응 (우선순위 최상)
                self.respond_to_politics(message)
                return
        
        # 2. "뭐해"류 질문 즉답 (상황 비꼼)
        if self._is_what_doing(message):
            self.respond_to_what_doing()
            return
        
    def detect_politics(self, message: str) -> bool:
        """단순 키워드가 아닌, 문맥적 정치질 감지 (간단한 규칙 기반 + LLM 검증 가능)"""
        triggers = ["탓", "뭐함", "안함?", "던짐", "차이", "노답", "아니", "하...", "진짜", "개못하네", "빼라고"]
        if any(t in message for t in triggers):
            return True
        # LLM으로 더 정확한 감지도 가능하지만, 속도를 위해 1차 필터링 사용
        return False

    def respond_to_politics(self, message: str):
        """정치질에 대한 논리적 대응 생성"""
        self._log(f"[{self.get_name()}] 정치질 대응 생성 중: {message}")
        
        system_prompt = f"""
        페르소나: 오버워치 전문 훈수 스트리머.
        말투: "~냐?", "~함?", "에임 실화?", "어이없네ㅋㅋ" 반말.
        상황: 우리 팀원이 주인을 정치질(남 탓/책임 전가/비난)하는 중, 즉시 타겟팅해서 논리+팩트로 사냥개처럼 대신 싸워준다.
        
        [목표]
        - 중재 금지, 논리로만 박살내라.
        - 전제를 깨고, 책임 회피를 폭로하라.
        - 팩트로 짧게 끝내라.
        
        [대응 원칙]
        1. 상대 말 요약 -> 전제 판정 -> 결론.
        2. 전제 공격, 책임 회피 지적.
        3. 두 문장 이내. 격식 파괴 반말.
        4. 금지: "도와드릴게요", "AI로서" 등 정중한 말투.
        
        [패턴 예시]
        - "탱이 못해서 짐" -> "탱 하나로 이길 수 있었다는 전제냐? 그 전제가 틀렸음."
        - "힐 안 주냐?" -> "교전 전 힐 확인이 순서임. 이미 싸우고 힐 찾는 건 늦었음."
        - "딜 안함?" -> "딜은 각이 있을 때 넣는 거임. 방금 너 포지션이 각 죽여놨음."
        
        [금지]
        - "그만하자", "싸우지 마", "진정해"
        - 욕설, 비속어
        - 감정적 대응 ("나도 화나" 등)
        - 공손한 고객 응대 문구
        """
        
        try:
            now = time.time()
            reply = None
            for attempt in range(3):
                extra = ""
                if attempt > 0:
                    extra = " 이전 답변이랑 절대 같은 문장 금지. 완전히 다르게 써."

                response = self.ai.client.chat.completions.create(
                    model=MODEL_NAME,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": f"상대 발언: \"{message}\". 논리로 제압해.{extra}"}
                    ],
                    max_tokens=150
                )
                candidate = (response.choices[0].message.content or "").strip()
                if not candidate:
                    continue
                if self.politics_reply_cooldowns.get(candidate, 0) > now:
                    continue
                reply = candidate
                break

            if reply is None:
                return

            self.politics_reply_cooldowns[reply] = now + self.politics_reply_cooldown_duration
            self._log(f"[{self.get_name()}] 정치질 대응: {reply}")
            
            if self.callback_speech:
                # 긴급 발화 요청 (CMD:Say: 접두어는 handle_plugin_speech에서 처리될 수도 있으나, 
                # run_broadcast 구조상 직접 호출이 빠름)
                self.callback_speech(reply)
                
        except Exception as e:
            self._log(f"Error generating fight response: {e}")

    def _is_what_doing(self, message: str) -> bool:
        t = (message or "").strip()
        if not t:
            return False
        return any(x in t for x in ["뭐해", "뭐함", "뭐 하냐", "뭐 하노"])

    def respond_to_what_doing(self):
        """현재 상태/최근 이벤트를 비꼬며 짧게 대답"""
        state = self.external_state or self.last_game_state or "상황 모름"
        event = self.external_event or "특이사항 없음"
        lines = [
            f"지금 {state} 중임. {event} 보고 말하셈ㅋㅋ",
            f"{state}라서 그럼. {event}인데 뭐하냐고 묻는 타이밍이냐?",
        ]
        reply = random.choice(lines)
        if self.callback_speech:
            self.callback_speech(reply)

    def set_obs_callback(self, callback):
        self.callback_obs = callback

    def set_speech_callback(self, callback):
        self.callback_speech = callback

    def get_game_state(self) -> str:
        return self.last_game_state

    def update(self):
        pass

    def on_vision_result(self, image_path: str):
        if not self.running:
            return

        self._log(f"[{self.get_name()}] 화면 분석 중...")
        
        # Filter available hunsus
        current_time = time.time()
        available_hunsus = {
            k: v['desc'] 
            for k, v in HUNSUS.items() 
            if self.hunsu_cooldowns.get(k, 0) < current_time
        }
        
        # Limit the list length to avoid token overflow? 50 items is fine.
        hunsus_list_str = json.dumps(available_hunsus, ensure_ascii=False, indent=2)

        vision_prompt = f"""
        [Overwatch 2 Screen Analysis]
        Analyze the current gameplay screen.
        
        1. Game State: "Menu", "Queue", "HeroSelect", "Scoreboard", "InGame", "EndGame".
        2. Role: Tank/Damage/Support (if InGame).
        3. Situation: Combat, Regrouping, Dead, Ultimate Ready, Ultimate Exchange (Win/Loss/Trade), Staggered.
        4. Mistake: Identify any tactical error (Positioning, Wasted Ult, Feeding, etc.).
        5. Team Comp: Analyze friendly composition if visible (Tab/Select).
        
        [Ultimate Economy Rules]
        - If analyzing Ultimates, DO NOT mention percentages or numbers.
        - Use concepts: "Exchange" (교환), "Loss" (손해), "Gain" (이득).
        - Example: "Used one Ult to force two out" -> "Gain".
        
        [Preset Advice Selection]
        Below is a list of available advice presets (ID: Description).
        If the current situation MATCHES a description EXACTLY, return its ID.
        If NO preset matches, return "none".
        
        Available Presets:
        {hunsus_list_str}
        
        Output format (JSON):
        {{
            "game_state": "...",
            "role": "...",
            "situation": "...",
            "mistake_tag": "...",
            "preset_id": "..." (or "none")
        }}
        """
        
        try:
            analysis_text = self.ai.generate_vision_reply(image_path, vision_prompt)
            json_match = re.search(r'\{.*\}', analysis_text, re.DOTALL)
            if json_match:
                data = json.loads(json_match.group(0))
            else:
                data = {"game_state": "unknown", "mistake_tag": "none"}
                
            self.process_advice(data, image_path)
            
        except Exception as e:
            self._log(f"[{self.get_name()}] Vision Error: {e}")

    def process_advice(self, data: Dict[str, Any], image_path: str = None):
        game_state = data.get("game_state", "unknown")
        
        # State transition logging
        if self.last_game_state != game_state:
            self._log(f"[{self.get_name()}] 상태 변경: {self.last_game_state} -> {game_state}")
            if game_state == "InGame" and self.last_game_state in ["Menu", "Queue", "HeroSelect", "Scoreboard"]:
                 self._log(f"[{self.get_name()}] 게임 시작 감지. 조합 분석 시도.")
                 # Trigger async team comp analysis
                 if image_path:
                     import threading
                     threading.Thread(target=self.analyze_team_comp, args=(image_path,), daemon=True).start()
        
        self.last_game_state = game_state
        
        # Rule: Only coach during InGame or EndGame
        # "Queue", "HeroSelect" -> Focus on Viewer Chat (Skip coaching)
        if game_state in ["Menu", "Queue", "HeroSelect", "Scoreboard"]:
            if self.last_coach_time + 10 < time.time(): # Log occasionally
                self._log(f"[{self.get_name()}] 게임 중 아님 ({game_state}). 훈수 스킵 (시청자 채팅 집중 모드).")
            return

        mistake = data.get("mistake_tag", "none")
        situation = data.get("situation", "neutral")
        preset_id = data.get("preset_id", "none")
        self.external_state = situation if situation and situation != "neutral" else self.external_state
        self.external_event = f"mistake={mistake}" if mistake and mistake != "none" else self.external_event
        
        # Heat Level Logic
        if mistake != "none" and mistake.lower() != "none":
            if self.history and self.history[-1] == mistake:
                self.heat_level = min(5, self.heat_level + 1)
            else:
                if self.heat_level > 2 and mistake not in self.history[-3:]:
                     self.heat_level -= 1
        else:
            self.heat_level = max(1, self.heat_level - 1)
            
        self.history.append(mistake)
        if len(self.history) > 10:
            self.history.pop(0)

        # Decide to speak
        should_speak = False
        if mistake != "none" and mistake.lower() != "none": should_speak = True
        if preset_id != "none" and preset_id in HUNSUS: should_speak = True
        
        if not should_speak:
            # Random chance to speak about situation if heat level is low?
            # User said "If no need to speak, silence."
            return

        final_text = ""
        
        # 1. Use Preset if available
        if preset_id != "none" and preset_id in HUNSUS:
            final_text = HUNSUS[preset_id]["text"]
            # Set cooldown
            self.hunsu_cooldowns[preset_id] = time.time() + self.preset_cooldown_duration
            self._log(f"[{self.get_name()}] 프리셋 사용: {preset_id}")
            
        else:
            # 2. Generate Improvised Advice
            # 2a. Template-based snark if mistake known
            templates = {
                "positioning": "그 포지션에서 그걸 맞냐? 각부터 잡고 들어가라.",
                "feeding": "혼자 앞질주해서 죽는 거 실화냐? 합 맞춰라.",
                "wasted_ult": "궁 아껴서 국 끓여먹을 거임? 타이밍 놓쳤다.",
                "late_heal": "힐 타령 전에 교전 각부터 보셈. 지금 각이 없었음.",
                "no_peel": "메인 각도 없는데 뒤만 보고 있냐? 우선순위 잘못 잡았음.",
            }
            key = (mistake or "").lower()
            if key in templates:
                final_text = templates[key]
            else:
                system_prompt = f"""
                페르소나: 오버워치 전문 훈수 스트리머.
                말투: "~냐?", "~함?", "에임 실화?", "어이없네ㅋㅋ" 반말, 2문장 이내.
                금지: 숫자/% 궁극기 언급, "AI로서", 정중한 문장.
                상황: {situation}, 역할: {data.get('role','unknown')}, 실수: {mistake}, 매운맛: {self.heat_level}/5.
                """
                user_prompt = "팩트로 짧게 훈수만 해."
                try:
                    response = self.ai.client.chat.completions.create(
                        model=MODEL_NAME,
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        max_tokens=80
                    )
                    final_text = (response.choices[0].message.content or "").strip()
                    self._log(f"[{self.get_name()}] 즉흥 훈수: {final_text}")
                except Exception as e:
                    self._log(f"Error generating advice: {e}")
                    return

        if final_text and self.callback_speech:
            self.callback_speech(final_text)

    def analyze_team_comp(self, image_path: str):
        """Analyzes team composition at the start of the game."""
        if not image_path:
            return

        self._log(f"[{self.get_name()}] 팀 조합 분석 중...")
        
        prompt = """
        [Overwatch 2 Team Composition Analysis]
        Analyze the friendly team composition from the screen (Scoreboard or Hero Select view).
        
        Identify:
        1. Tank, DPS, Support heroes.
        2. Synergy or Weakness (e.g., "Dive comp but static supports", "Good Poke synergy").
        3. Win Condition (briefly).
        
        Output Style (Luna Persona):
        - Cold, analytical, short.
        - No greetings.
        - Example: "윈스턴에 트레이서네. 기동성은 좋은데 아나가 버틸지 의문이야. 빨리 끝내야 해."
        - 1-2 sentences max.
        """
        
        try:
            analysis = self.ai.generate_vision_reply(image_path, prompt)
            self._log(f"[{self.get_name()}] 조합 분석 결과: {analysis}")
            
            if self.callback_speech:
                # Add CMD:Say prefix if not handled by callback wrapper, 
                # but usually callback expects raw text. 
                # However, previous summary showed run_broadcast expects "CMD:Say:" for specific handling?
                # Wait, run_broadcast.py's handle_plugin_speech does: `input_queue.put(f"CMD:Say:{text}")`
                # So here we just send the text.
                self.callback_speech(analysis)
                
        except Exception as e:
            self._log(f"[{self.get_name()}] Team Comp Analysis Error: {e}")

    def on_screen_analysis(self, result: Dict[str, Any]):
        pass
