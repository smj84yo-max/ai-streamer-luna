import random
import time
from collections import deque

class JokeManager:
    def __init__(self):
        self.cooldown = 0  # Remaining turns before next joke is allowed
        self.last_user_inputs = deque(maxlen=5) # For repetition detection
        self.state = "NORMAL" # NORMAL, JOKE_MODE
        
        # Trigger A Keywords (Provocation)
        self.provocation_keywords = ["못하네", "왜 그럼", "접어라", "바보", "허접", "망했네", "실화냐", "에반데"]
        
        # Joke Types and Instructions
        self.joke_instructions = {
            "fake_hurt": "Trigger A (도발) 감지됨. '가짜 긁힘' 농담을 1회 수행해. (예: '아 뼈 맞았어', '그 말은 좀 아프다'). 길게 설명하지 마.",
            "self_deprecating": "Trigger B (실수) 감지됨. '자기비하' 농담을 1회 수행해. (예: '이건 내 문제다', '손이 뇌를 거부하네'). 변명하지 마.",
            "chat_meta": "Trigger C (반복) 감지됨. '채팅 메타' 농담을 1회 수행해. (예: '오늘 채팅창 고장났냐', '이 채팅이 오늘 메인 주제네').",
            "reaction_joke": "Trigger D (후원) 감지됨. '리액션 농담'을 짧게 1회 수행해. 감사 인사는 짧게 하고 드립을 쳐.",
            "monologue_joke": "Trigger E (공백) 감지됨. '짧은 혼잣말 농담'을 1회 수행해. (예: '나 혹시 왕따인가?', '채팅창 얼었네')."
        }

    def update_cooldown(self):
        """Decrease cooldown by 1 if active."""
        if self.cooldown > 0:
            self.cooldown -= 1

    def check_trigger(self, user_input, is_donation=False, is_silence=False, is_game_error=False):
        """
        Checks for triggers and returns a system instruction if a joke should be performed.
        Returns None if no joke should be performed (due to cooldown or no trigger).
        """
        
        # 1. Update Cooldown (This is called before processing current turn, so we check cooldown first)
        # But actually, cooldown should be decremented AFTER a normal turn. 
        # So we just check here.
        
        if self.cooldown > 0:
            return None # Cool-down active, no jokes allowed

        trigger_type = None

        # Check Triggers
        if is_donation:
            trigger_type = "reaction_joke"
        elif is_silence:
            trigger_type = "monologue_joke"
        elif is_game_error:
            trigger_type = "self_deprecating"
        else:
            # Text analysis triggers
            if any(keyword in user_input for keyword in self.provocation_keywords):
                trigger_type = "fake_hurt"
            elif self._check_repetition(user_input):
                trigger_type = "chat_meta"
        
        if trigger_type:
            # Activate Joke Mode
            self.state = "JOKE_MODE"
            self.cooldown = random.randint(2, 4) # Set cooldown for next 2-4 turns
            return self.joke_instructions[trigger_type]
        
        return None

    def _check_repetition(self, user_input):
        """Check if the exact same message appeared 2-3 times recently."""
        self.last_user_inputs.append(user_input)
        if len(self.last_user_inputs) < 3:
            return False
        
        # Check last 3 messages
        recent = list(self.last_user_inputs)[-3:]
        if recent.count(user_input) >= 2: # Appeared 2+ times in last 3
            return True
        return False

    def get_post_joke_instruction(self):
        """Instruction to enforce calm state after a joke."""
        return "[System] 농담 쿨타임 중입니다. 절대 농담하지 말고, 담담하고 짧게 정보만 전달하거나 반응하세요."
