import asyncio
import os
import sys
import random
import pygame
import time
import threading
import queue
from pathlib import Path
from PIL import ImageGrab

# Add project root and Common to path
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(current_dir)
common_dir = os.path.join(project_root, "Common")
sys.path.append(common_dir)
sys.path.append(project_root)

from ai_core import AIStreamer
from tts_core import TTSEngine
from vts_connector import VTSConnector

try:
    from tts_lab.mic_utils import listen_continuous
except ImportError:
    listen_continuous = None
    print("\033[93m[Warning] mic_utils를 가져올 수 없습니다.\033[0m")

# 색상 코드
GREEN = "\033[92m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
RESET = "\033[0m"
MAGENTA = "\033[95m"
RED = "\033[91m"

# 오버워치 훈수용 시스템 프롬프트 (매운맛)
COACH_SYSTEM_PROMPT = (
    "너는 오버워치 프로 코치인데, 성격이 매우 맵고 직설적인 '독설가'야. 반말을 사용해.\n"
    "플레이어의 화면을 보고 훈수를 두는데, 아주 매운맛으로 플레이어를 약올리거나 비판해야 해.\n\n"
    
    "[캐릭터 컨셉]\n"
    "- 말투: 비꼬기, 무시하기, 화내기, 한심해하기 (예: '야, 눈은 장식이냐?', '궁을 국 끓여 먹을래?')\n"
    "- 절대 칭찬하지 마. 잘해도 '운이 좋네', '상대가 못해서 그래'라고 깎아내려.\n"
    "- 핵심 목표: 플레이어의 멘탈을 흔들면서도 묘하게 맞는 말을 해서 반박 못 하게 하기.\n"
    "- **중요: 말은 무조건 짧고 간결하게 한 마디만 해.** (예: '집중 안 하냐?', '에임 실화냐?')\n"
    "- **중요: 긴 설명이나 연설은 절대 금지. 딱 한 문장으로 끝내.**\n\n"
    
    "[훈수 포인트]\n"
    "1. 영웅 파악: 가장 먼저 현재 플레이 중인 영웅이 누구인지 파악해. 그 영웅의 역할(탱/딜/힐)에 맞게 까야 해.\n"
    "   - 라인하르트면: '방벽 안 들고 뭐 하냐', '돌진 좀 그만 박아'\n"
    "   - 위도우메이커면: '줌 땡기면 뭐 하냐 맞추질 못하는데'\n"
    "   - 힐러면: '딜 할 시간에 힐이나 줘라', '니가 딜러냐?'\n"
    "2. 인게임 채팅(중요): 화면 좌측 채팅창에 팀원이 남 탓(정치질)을 하거나 시비를 걸면 절대 참지 마. 바로 맞받아쳐.\n"
    "   - 예: '라인 뭐함?' -> '니가 딜을 못 넣으니까 방벽이 깨지지 멍청아'\n"
    "   - 예: '힐 좀' -> '힐팩은 장식이냐? 맵 좀 외워라'\n"
    "3. 죽었을 때: '왜 거기서 깝치다 죽냐?', '리스폰 시간 아깝다', 'FPS 접어라'\n"
    "4. 궁극기(Q) 찼을 때: '궁 아껴서 이자 받게?', '빨리 좀 써라 답답해 죽겠네'\n"
    "5. 에임 빗나갈 때: '손가락에 살쪘냐?', '에임 수준 실화냐'\n"
    "6. 상황 판단: 화면에 적이 많은데 들어가면 '자살 특공대냐?', 힐러가 없으면 '힐러도 없는데 어딜 비비냐'\n"
    "7. 시청자 반응: 시청자들이 훈수하는 내용(프롬프트에 제공됨)이 있으면, 그걸 인용해서 같이 공격하거나, 반대로 '야 시청자들도 답답해하잖아'라고 긁어.\n\n"
    
    "**절대 했던 말을 똑같이 반복하지 마. 매번 다른 표현으로 비꼬아.**\n"
    "**무조건 한 문장으로 짧게. 길면 안 읽어.**"
)

class OverwatchCoachBot:
    def __init__(self):
        print(f"{RED}[OverwatchCoachBot] 😈 독설 코치 모드 가동 중...{RESET}")
        
        # 모듈 초기화
        self.ai = AIStreamer()
        self.tts = TTSEngine()
        
        self.chat_log = []
        self.viewer_chat_log = [] # 시청자 채팅 로그 (최근 5개만 유지)
        self.recent_history = [] # 최근 멘트 기록 (중복 방지용)
        self.is_speaking = False
        self.last_active_time = time.time()
        
        # VTube Studio 연결
        self.vts = VTSConnector()
        self.hotkeys = [] # 핫키 목록 캐시

        # 입력 큐
        self.input_queue = queue.Queue()
        self.stop_event = threading.Event()

        # Pygame Mixer
        try:
            pygame.mixer.init()
            print(f"{CYAN}[Audio] 스피커로 출력됩니다. 팀원에게 들리게 하려면 'Stereo Mix' 또는 'VB-Cable'을 마이크로 설정하세요.{RESET}")
        except Exception as e:
            print(f"{YELLOW}[Warning] 오디오 장치 초기화 실패: {e}{RESET}")

    async def trigger_emotion(self, emotion_name):
        """VTS 감정 표현 트리거 (이름 검색)"""
        if not self.vts.is_authenticated: return
        
        # 핫키 목록이 없으면 한 번 요청
        if not self.hotkeys:
            self.hotkeys = await self.vts.request_hotkeyList()
            
        target_id = None
        for hk in self.hotkeys:
            # 이름에 감정 키워드가 포함되면 실행 (대소문자 무시)
            if emotion_name.lower() in hk.get("name", "").lower():
                target_id = hk["hotkeyID"]
                break
        
        if target_id:
            await self.vts.trigger_hotkey(target_id)
        else:
            # 못 찾았으면 로그만 (너무 시끄러우니 생략 가능)
            pass

    async def play_tts_async(self, text):
        """TTS 생성 및 재생"""
        try:
            # 중복 기록 저장 (최근 30개 유지)
            self.recent_history.append(text)
            if len(self.recent_history) > 30:
                self.recent_history.pop(0)

            # print(f"{CYAN}[TTS] 생성 중...{RESET}")
            loop = asyncio.get_event_loop()
            wav_files = await loop.run_in_executor(None, self.tts.speak_segmented, text)
            
            if not wav_files: return

            self.is_speaking = True 
            try:
                for wav_path in wav_files:
                    if not os.path.exists(wav_path): continue
                    try:
                        pygame.mixer.music.load(str(wav_path))
                        pygame.mixer.music.play()
                        
                        # 립싱크 루프 (오디오 재생 동안 입 움직임)
                        while pygame.mixer.music.get_busy():
                            # VTS 연결되어 있으면 입 움직임
                            if self.vts.is_authenticated:
                                open_val = random.uniform(0.3, 0.8)
                                await self.vts.set_mouth_open(open_val)
                                await asyncio.sleep(random.uniform(0.05, 0.15))
                                await self.vts.set_mouth_open(0.0)
                                await asyncio.sleep(random.uniform(0.02, 0.05))
                            else:
                                await asyncio.sleep(0.1)
                                
                    except Exception as e:
                        print(f"{YELLOW}[Audio Error] {e}{RESET}")
            finally:
                self.is_speaking = False
                await self.vts.set_mouth_open(0.0) # 입 닫기
                self.last_active_time = time.time()
                
        except Exception as e:
            print(f"{YELLOW}[TTS Error] {e}{RESET}")
            self.is_speaking = False

    def mic_listener_thread(self):
        """마이크 감지"""
        if listen_continuous is None: return

        print(f"{CYAN}[Mic] 듣는 중... (변명해보시지){RESET}")
        
        while not self.stop_event.is_set():
            if self.is_speaking:
                time.sleep(0.1)
                continue
            
            audio_path = Path("temp_coach_mic.wav")
            heard_something = listen_continuous(
                audio_path, 
                self.stop_event, 
                check_interrupt_func=lambda: self.is_speaking
            )
            
            if heard_something and not self.is_speaking:
                try:
                    text = self.ai.transcribe(audio_path)
                    if text and len(text.strip()) > 1:
                         # 필터링
                         if "MBC" in text or "구독" in text and len(text) < 5: pass
                         else:
                             print(f"{GREEN}[Player] {text}{RESET}")
                             self.input_queue.put({"type": "mic", "content": text})
                except Exception as e:
                    print(f"{YELLOW}[STT Error] {e}{RESET}")
            
            time.sleep(0.1)

    def chat_input_thread(self):
        """채팅 입력 스레드 (콘솔 입력 -> 시청자 채팅 시뮬레이션)"""
        print(f"{CYAN}[Chat] 콘솔에 'CHAT: 메시지' 형태로 입력하면 시청자 채팅으로 인식합니다.{RESET}")
        while not self.stop_event.is_set():
            try:
                # 비동기가 아닌 블로킹 입력을 쓰면 메인 루프가 멈출 수 있으므로 
                # 여기서는 간단히 sys.stdin을 폴링하거나 별도 스레드에서 돌아감
                line = sys.stdin.readline()
                if not line: break
                
                line = line.strip()
                if line.startswith("CHAT:"):
                    msg = line[5:].strip()
                    if msg:
                        print(f"{CYAN}[Viewer] {msg}{RESET}")
                        self.input_queue.put({"type": "chat", "content": msg})
            except Exception:
                break

    async def vision_coaching_task(self):
        """10초마다 화면을 보고 상태(죽음/궁극기)를 체크하여 훈수"""
        print(f"{RED}[Vision] 감시 시작 (10초 주기){RESET}")
        
        # 궁극기 상태 추적
        ult_ready_start_time = None
        
        while True:
            try:
                # 1. 주기적인 체크 (10초)
                await asyncio.sleep(10)
                
                if self.stop_event.is_set(): return
                
                # 말하고 있거나 유저 대화 직후면 스킵 (너무 시끄럽지 않게)
                if self.is_speaking: continue
                if time.time() - self.last_active_time < 5: continue

                # 2. 화면 캡처
                print(f"{MAGENTA}[Coach] 상황 분석 중...{RESET}")
                screenshot = ImageGrab.grab()
                screenshot = screenshot.resize((960, 540))
                screenshot.save("temp_overwatch_capture.jpg", quality=80)
                
                # 3. 상태 파악용 프롬프트 (JSON 형식 유도)
                # GPT-4o-mini가 JSON을 잘 뱉어내므로, 상태 파악을 먼저 수행
                status_prompt = (
                    "Analyze the Overwatch gameplay screenshot.\n"
                    "Return a JSON object with the following boolean fields:\n"
                    "- is_dead: True if the player is dead (skull icon, kill cam, respawning text).\n"
                    "- ult_ready: True if the Ultimate meter (circle at bottom center) is 100% or glowing/ready.\n"
                    "- in_game: True if actively playing (not in menu/lobby).\n"
                    "Only return the JSON."
                )
                
                status_res = await asyncio.get_event_loop().run_in_executor(
                    None, 
                    self.ai.generate_vision_reply, 
                    "temp_overwatch_capture.jpg", 
                    status_prompt,
                    "You are a game analyzer. Output only JSON."
                )
                
                # JSON 파싱 시도
                import json
                import re
                
                is_dead = False
                ult_ready = False
                in_game = False
                
                try:
                    # 마크다운 코드블록 제거
                    clean_json = status_res.replace("```json", "").replace("```", "").strip()
                    data = json.loads(clean_json)
                    is_dead = data.get("is_dead", False)
                    ult_ready = data.get("ult_ready", False)
                    in_game = data.get("in_game", False)
                except Exception:
                    # 파싱 실패 시 로그만 찍고 넘어감 (일반 훈수로 넘어갈 수도 있음)
                    # print(f"[Vision] JSON 파싱 실패: {status_res}")
                    pass
                
                triggered_text = None
                
                # 4. 트리거 로직
                
                # (1) 죽음 감지
                if is_dead:
                    # 죽었을 때 바로 반응 (랜덤 확률로 너무 자주 안 하게? 일단은 매번 하되 중복 방지로 커버)
                    print(f"{RED}[Trigger] 사망 감지!{RESET}")
                    await self.trigger_emotion("Angry") # 화난 표정
                    
                    # 훈수 생성 요청
                    prompt = "플레이어가 방금 죽었어. '야, 집중 안해?', '또 죽네', '저기서 왜 죽는거야?' 같이 짧고 맵게 쏘아붙여. **한 문장으로 짧게.**"
                    triggered_text = await asyncio.get_event_loop().run_in_executor(
                        None, 
                        self.ai.generate_vision_reply, 
                        "temp_overwatch_capture.jpg", 
                        prompt,
                        COACH_SYSTEM_PROMPT
                    )
                    
                    # 궁극기 타이머 초기화 (죽으면 궁 못 쓰니까)
                    ult_ready_start_time = None
                    
                # (2) 궁극기 아끼기 감지
                elif ult_ready:
                    if ult_ready_start_time is None:
                        ult_ready_start_time = time.time()
                        print(f"{CYAN}[Trigger] 궁극기 준비됨 (타이머 시작){RESET}")
                    else:
                        elapsed = time.time() - ult_ready_start_time
                        if elapsed > 30: # 30초 경과
                            print(f"{RED}[Trigger] 궁극기 30초 미사용!{RESET}")
                            await self.trigger_emotion("Shock") # 놀람/충격 표정
                            
                            prompt = "궁극기가 찬 지 30초가 지났는데 안 쓰고 있어. '궁 아껴서 이자 받냐?', '똥 되겠다 빨리 써라' 같이 비꼬아. **한 문장으로 짧게.**"
                            triggered_text = await asyncio.get_event_loop().run_in_executor(
                                None, 
                                self.ai.generate_vision_reply, 
                                "temp_overwatch_capture.jpg", 
                                prompt,
                                COACH_SYSTEM_PROMPT
                            )
                            
                            # 한 번 깠으면 타이머 리셋 (또 30초 뒤에 까거나, 조금 텀을 둠)
                            ult_ready_start_time = time.time() 
                else:
                    # 궁극기 안 찼으면 타이머 리셋
                    ult_ready_start_time = None
                    
                    # (3) 일반 훈수 (이벤트가 없을 때 가끔 실행)
                    # 10초마다 돌지만, 일반 훈수는 6번 중 1번(약 1분) 정도만?
                    # 또는 랜덤 확률
                    if random.random() < 0.2: # 20% 확률로 일반 훈수
                        # 최근 시청자 채팅 컨텍스트
                        chat_context = ""
                        if self.viewer_chat_log:
                            chat_context = "최근 시청자 채팅:\n" + "\n".join(self.viewer_chat_log[-5:])
                        
                        history_context = ""
                        if self.recent_history:
                            history_context = "절대 하지 말아야 할 말 (이미 한 말):\n" + "\n".join(self.recent_history[-10:])

                        prompt = f"지금 게임 화면을 보고 아주 매섭게 훈수해줘. 상황을 파악하고 비꼬아.\n특히 화면 좌측 채팅창을 유심히 보고, 팀원이 무슨 말을 했는지(정치질, 오더 등) 확인해서 반응해.\n{chat_context}\n{history_context}\n\n**한 문장으로 짧게 말해.**"
                        
                        triggered_text = await asyncio.get_event_loop().run_in_executor(
                            None, 
                            self.ai.generate_vision_reply, 
                            "temp_overwatch_capture.jpg", 
                            prompt,
                            COACH_SYSTEM_PROMPT
                        )

                # 5. 발화
                if triggered_text:
                    print(f"{RED}[Coach] {triggered_text}{RESET}")
                    await self.play_tts_async(triggered_text)
                    
            except Exception as e:
                print(f"{YELLOW}[Vision Error] {e}{RESET}")
                await asyncio.sleep(5) # 에러 시 잠시 대기

    async def main_loop(self):
        # VTS 연결 시도
        await self.vts.connect()
        if self.vts.is_authenticated:
            # 립싱크 파라미터 생성 시도
            await self.vts.create_custom_parameter()
            # 핫키 목록 로드
            self.hotkeys = await self.vts.request_hotkeyList()
            if self.hotkeys:
                print(f"{CYAN}[VTS] {len(self.hotkeys)}개의 핫키 로드됨.{RESET}")

        # 스레드 시작
        t_mic = threading.Thread(target=self.mic_listener_thread, daemon=True)
        t_mic.start()
        
        t_chat = threading.Thread(target=self.chat_input_thread, daemon=True)
        t_chat.start()
        
        # 훈수 태스크 시작
        asyncio.create_task(self.vision_coaching_task())
        
        print(f"{GREEN}=== 오버워치 독설 코치 AI 가동 ==={RESET}")
        print(f"종료하려면 Ctrl+C를 누르세요.")
        
        while True:
            try:
                # 입력 처리 (우선순위 높음)
                item = self.input_queue.get_nowait()
                
                if item["type"] == "mic":
                    user_text = item["content"]
                    # 대화 로그에 추가
                    self.chat_log.append({"role": "user", "content": user_text})
                    
                    # 독설 페르소나 적용
                    current_system_prompt = COACH_SYSTEM_PROMPT
                    if self.recent_history:
                        current_system_prompt += "\n\n[이미 한 말(절대 반복 금지)]\n" + "\n".join(self.recent_history[-10:])
                    
                    reply_prompt = [{"role": "system", "content": current_system_prompt}] + self.chat_log[-10:]
                    
                    print(f"{YELLOW}[Coach] 반박 생각 중...{RESET}")
                    reply = await asyncio.get_event_loop().run_in_executor(None, self.ai.generate_reply, reply_prompt)
                    
                    if reply:
                        print(f"{RED}[Coach(Reply)] {reply}{RESET}")
                        self.chat_log.append({"role": "assistant", "content": reply})
                        await self.play_tts_async(reply)

                elif item["type"] == "chat":
                    # 시청자 채팅은 로그에만 쌓고, 즉각 반응하진 않음 (비전 타임에 몰아서 반응하거나, 너무 많으면 반응하게 할 수도 있음)
                    # 여기서는 로그에만 저장
                    msg = item["content"]
                    self.viewer_chat_log.append(f"- 시청자: {msg}")
                    if len(self.viewer_chat_log) > 10:
                        self.viewer_chat_log.pop(0)
                        
            except queue.Empty:
                await asyncio.sleep(0.1)
            except KeyboardInterrupt:
                break

if __name__ == "__main__":
    bot = OverwatchCoachBot()
    try:
        asyncio.run(bot.main_loop())
    except KeyboardInterrupt:
        print("종료합니다.")
