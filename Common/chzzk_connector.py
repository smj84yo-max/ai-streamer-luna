import asyncio
import os
import sys
from pathlib import Path

# Add project root to path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# Config
try:
    from config import (
        CHZZK_CHANNEL_ID, 
        CHZZK_NID_AUT, 
        CHZZK_NID_SES,
        CHZZK_CLIENT_ID,
        CHZZK_CLIENT_SECRET,
        CHZZK_REDIRECT_URL
    )
    from ai_core import AIStreamer
    from tts_core import TTSEngine
    from vts_connector import VTSConnector
except ImportError:
    from Common.config import (
        CHZZK_CHANNEL_ID, 
        CHZZK_NID_AUT, 
        CHZZK_NID_SES,
        CHZZK_CLIENT_ID,
        CHZZK_CLIENT_SECRET,
        CHZZK_REDIRECT_URL
    )
    from Common.ai_core import AIStreamer
    from Common.tts_core import TTSEngine
    from Common.vts_connector import VTSConnector
import random
import re

# 색상 코드
GREEN = "\033[92m"
YELLOW = "\033[93m"
RESET = "\033[0m"

class ChzzkConnector:
    def __init__(self, input_queue=None, *, channel_id: str | None = None, nid_aut: str | None = None, nid_ses: str | None = None):
        print(f"{GREEN}[ChzzkBot] 초기화 중...{RESET}")
        
        self.input_queue = input_queue
        self.client = None
        
        self.channel_id = (channel_id or CHZZK_CHANNEL_ID or "").strip()
        self.nid_aut = (nid_aut or CHZZK_NID_AUT or "").strip()
        self.nid_ses = (nid_ses or CHZZK_NID_SES or "").strip()

        # 기본은 비공식(예전 방식)로 유지: 공식 API는 브라우저 로그인/리디렉션 때문에
        # 환경에 따라 UI가 멈춘 것처럼 보이거나, 채팅 구독 로직이 달라질 수 있음
        self.use_official = bool(str(os.getenv("CHZZK_USE_OFFICIAL", "0")).strip() == "1")
        if self.use_official and (not CHZZK_CLIENT_ID or CHZZK_CLIENT_ID == "YOUR_CLIENT_ID_HERE"):
            self.use_official = False

        if self.use_official:
            print(f"{GREEN}[ChzzkBot] 공식 API 모드로 동작합니다.{RESET}")
            try:
                from chzzkpy import Client
                self.client = Client(CHZZK_CLIENT_ID, CHZZK_CLIENT_SECRET)
                self.client.event(self.on_chat_official)
                self.client.event(self.on_connect_official)
            except ImportError as e:
                print(f"{YELLOW}[Error] chzzkpy 라이브러리를 찾을 수 없거나 로드할 수 없습니다.{RESET}")
                print(f"Error details: {e}")
                raise e
        else:
            print(f"{YELLOW}[ChzzkBot] 비공식 API 모드로 동작합니다.{RESET}")
            from chzzkpy.unofficial.chat import ChatClient
            if not self.channel_id or self.channel_id == "YOUR_CHANNEL_ID_HERE":
                raise ValueError("CHZZK_CHANNEL_ID가 설정되지 않았습니다")
            self.client = ChatClient(self.channel_id)

            @self.client.event
            async def on_connect():
                await self.on_connect_unofficial()

            @self.client.event
            async def on_chat(message):
                await self.on_chat_unofficial(message)

    # --- Unofficial Events ---
    async def on_connect_unofficial(self):
        print(f"{GREEN}[ChzzkBot] {self.channel_id} 채널 채팅에 연결되었습니다!{RESET}")
        if self.input_queue:
            self.input_queue.put(("System", f"치지직({self.channel_id}) 연결 성공! ✅", "System"))

    async def on_chat_unofficial(self, message):
        content = message.content
        sender = message.profile.nickname
        await self.handle_message(content, sender, message_obj=None)

    # --- Official Events ---
    async def on_chat_official(self, message):
        content = message.content
        sender = message.profile.nickname
        await self.handle_message(content, sender, message_obj=message)

    async def on_connect_official(self):
        print(f"{GREEN}[ChzzkBot] 공식 API 연결 성공!{RESET}")
        if self.input_queue:
            self.input_queue.put(("System", "치지직 공식 API 연결 성공! ✅", "System"))

    # --- Common Logic ---
    async def handle_message(self, content, sender, message_obj=None):
        if not content: return
        
        # 봇 자신의 메시지 무시
        if sender == "LunaAI" or sender == "루나": return

        try:
            if str(os.getenv("CHZZK_DEBUG_PRINT", "0")).strip() == "1":
                print(f"[Chzzk] {sender}: {content}")
        except Exception:
            pass

        donation = self._try_parse_donation(content, sender)
        if donation:
            donor, amount, message = donation
            if self.input_queue:
                self.input_queue.put(("Donation", message, donor, int(amount)))
            return

        if self.input_queue:
            self.input_queue.put(("Chzzk", content, sender))
        else:
            # 큐가 없으면 그냥 출력만 (디버깅용)
            print(f"[Chzzk Debug] Queue not connected. Message: {content}")

    def _try_parse_donation(self, content: str, sender: str):
        t = (content or "").strip()
        if not t:
            return None

        if ("후원" not in t and "치즈" not in t and "Cheese" not in t and "donation" not in t.lower()):
            return None

        patterns = [
            r"(?P<donor>[^\s]+)\s*님(?:이)?\s*(?P<amount>[0-9,]+)\s*치즈\s*후원",
            r"(?P<amount>[0-9,]+)\s*치즈\s*후원",
            r"후원\s*(?P<amount>[0-9,]+)",
        ]
        for p in patterns:
            m = re.search(p, t)
            if not m:
                continue
            donor = (m.groupdict().get("donor") or sender or "").strip() or "익명"
            amt_raw = (m.groupdict().get("amount") or "0").replace(",", "")
            try:
                amt = int(amt_raw)
            except Exception:
                amt = 0
            if amt <= 0:
                continue
            return donor, amt, t

        m = re.search(r"([0-9,]{3,})", t)
        if m and ("치즈" in t or "후원" in t):
            try:
                amt = int(m.group(1).replace(",", ""))
                if amt > 0:
                    return (sender or "익명"), amt, t
            except Exception:
                pass
        return None

    async def connect(self):
        """치지직 연결 시작"""
        if self.use_official:
            print(f"{GREEN}[ChzzkBot] 공식 클라이언트 시작...{RESET}")
            try:
                await self.client.start()
            except AttributeError:
                print(f"{YELLOW}[ChzzkBot] 공식 API start() 미지원. run()을 사용하세요.{RESET}")
            except Exception as e:
                print(f"{YELLOW}[ChzzkBot] 공식 API 연결 실패: {e}{RESET}")
        else:
            print(f"{GREEN}[ChzzkBot] 비공식 클라이언트 시작...{RESET}")
            try:
                # 비공식 라이브러리(chzzkpy) 최신 버전에서는 run()이 블로킹이고 start()가 비동기입니다.
                # 하지만 여기는 asyncio 태스크 내부이므로 start()를 써야 합니다.
                await self.client.start()
            except Exception as e:
                print(f"{YELLOW}[ChzzkBot] 연결 오류: {e}{RESET}")
                print(f"{YELLOW}[Tip] 비공식 API 로그인을 위해 NID_AUT, NID_SES 값을 확인해주세요.{RESET}")


    def run(self):
        if self.use_official:
            print(f"{GREEN}[ChzzkBot] 공식 API 클라이언트 시작 (브라우저 로그인이 필요합니다){RESET}")
            from chzzkpy import UserPermission
            
            async def main_official():
                try:
                    # Parse redirect URL to get host/port/path
                    host, port, path = "localhost", 8080, "/"
                    try:
                        from yarl import URL
                        r_url = URL(CHZZK_REDIRECT_URL)
                        host = r_url.host or host
                        port = r_url.port or port
                        path = r_url.path or path
                    except Exception:
                        try:
                            from urllib.parse import urlparse
                            u = urlparse(CHZZK_REDIRECT_URL)
                            host = u.hostname or host
                            port = u.port or port
                            path = u.path or path
                        except Exception:
                            pass
                    
                    print(f"{GREEN}[ChzzkBot] 로그인 창을 여는 중... (URL: {CHZZK_REDIRECT_URL}){RESET}")
                    print(f"{GREEN}[ChzzkBot] 리디렉션 대기 중 (Host: {host}, Port: {port}, Path: {path}){RESET}")
                    
                    # Pass redirect_url and other params to login
                    # If redirect_url is https, we might need ssl=True, but that requires a cert.
                    # Usually, chzzkpy handles the browser opening automatically.
                    user_client = None
                    try:
                        user_client = await self.client.login(
                            redirect_url=CHZZK_REDIRECT_URL,
                            remote_host=host,
                            remote_port=port,
                            remote_path=path
                        )
                    except TypeError:
                        user_client = await self.client.login(redirect_url=CHZZK_REDIRECT_URL)
                    except Exception:
                        user_client = await self.client.login(redirect_url=CHZZK_REDIRECT_URL)

                    nickname = None
                    try:
                        nickname = getattr(getattr(user_client, "user", None), "nickname", None)
                        if not nickname:
                            nickname = getattr(getattr(user_client, "profile", None), "nickname", None)
                        if not nickname:
                            nickname = getattr(user_client, "nickname", None)
                    except Exception:
                        nickname = None

                    if nickname:
                        print(f"{GREEN}[ChzzkBot] 로그인 성공! 사용자: {nickname}{RESET}")
                    else:
                        print(f"{GREEN}[ChzzkBot] 로그인 성공!{RESET}")
                    print(f"{GREEN}[ChzzkBot] 채팅 연결을 시작합니다...{RESET}")
                    try:
                        await user_client.connect(UserPermission.all())
                    except Exception:
                        await self.client.connect(UserPermission.all())
                except Exception as e:
                    print(f"{YELLOW}[ChzzkBot] 공식 API 로그인 오류 발생: {e}{RESET}")
                    import traceback
                    traceback.print_exc()
            
            loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(loop)
                loop.run_until_complete(main_official())
            finally:
                try:
                    loop.close()
                finally:
                    try:
                        asyncio.set_event_loop(None)
                    except Exception:
                        pass
            
        else:
            # Unofficial run
            if self.nid_aut and self.nid_aut != "YOUR_NID_AUT_HERE":
                print(f"{GREEN}[ChzzkBot] 로그인 시도 중...{RESET}")
                self.client.run(self.nid_aut, self.nid_ses)
            else:
                print(f"{YELLOW}[ChzzkBot] 로그인 정보가 없어 익명으로 접속합니다.{RESET}")
                self.client.run()

if __name__ == "__main__":
    bot = ChzzkBot()
    bot.run()
