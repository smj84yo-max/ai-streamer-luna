
import asyncio
import json
import websockets
import os
import time
import logging
try:
    from config import VTS_HOST, VTS_PORT, VTS_PLUGIN_NAME, VTS_PLUGIN_DEVELOPER
except ImportError:
    from Common.config import VTS_HOST, VTS_PORT, VTS_PLUGIN_NAME, VTS_PLUGIN_DEVELOPER

class VTSConnector:
    def __init__(self):
        # Force 127.0.0.1 to avoid localhost resolution issues on Windows
        host = "127.0.0.1" if VTS_HOST == "localhost" else VTS_HOST
        self.uri = f"ws://{host}:{VTS_PORT}"
        # Use absolute path for token file in Common directory
        current_dir = os.path.dirname(os.path.abspath(__file__))
        self.token_file = os.path.join(current_dir, "vts_token.txt")
        self.auth_token = self.load_token()
        self.websocket = None
        self.is_authenticated = False
        self.request_id = 0
        self.lock = asyncio.Lock()
        
        # Connection management
        self.last_connect_attempt = 0
        self.connect_cooldown = 5.0 # Seconds between connection attempts

    def load_token(self):
        if os.path.exists(self.token_file):
            with open(self.token_file, "r") as f:
                return f.read().strip()
        return None

    def save_token(self, token):
        with open(self.token_file, "w") as f:
            f.write(token)
        self.auth_token = token

    @property
    def is_connected(self):
        if self.websocket is None:
            return False
            
        # 1. Try 'open' property (Newer websockets)
        try:
            return self.websocket.open
        except AttributeError:
            pass
            
        # 2. Try 'closed' property (Older/Other)
        try:
            return not self.websocket.closed
        except AttributeError:
            pass
            
        # 3. Try 'state' property (1 = OPEN)
        try:
            # Check if state is OPEN (usually 1)
            # Some libraries use enum, but int comparison often works
            return getattr(self.websocket, 'state', 0) == 1
        except Exception:
            pass
            
        # 4. Fallback: If we have a socket object but can't verify, 
        # assume connected and let send() fail if it's broken.
        return True

    async def connect(self):
        # Cooldown check
        if time.time() - self.last_connect_attempt < self.connect_cooldown:
            return

        self.last_connect_attempt = time.time()
        retry_count = 0
        max_retries = 3
        
        while retry_count < max_retries:
            try:
                self.websocket = await websockets.connect(self.uri)
                logging.debug(f"[VTS] Connected to {self.uri}")
                await self.authenticate()
                return
            except Exception as e:
                retry_count += 1
                logging.debug(f"[VTS] Connection failed (Attempt {retry_count}/{max_retries}): {e}")
                if retry_count < max_retries:
                    await asyncio.sleep(2)
        
        logging.debug(f"[VTS] Final connection failure. Please check if VTube Studio is running and API is enabled on port {VTS_PORT}.")

    async def send_request(self, message_type, data=None, wait_for_response=True):
        async with self.lock:
            # Auto-reconnect if needed
            if not self.websocket or not self.is_connected:
                logging.debug("[VTS] Connection lost. Attempting to reconnect...")
                try:
                    await self.connect()
                except Exception as e:
                    logging.debug(f"[VTS] Auto-reconnect failed: {e}")
                    return None

            if not self.websocket:
                return None
            
            req_id = str(self.request_id)
            self.request_id += 1
            
            payload = {
                "apiName": "VTubeStudioPublicAPI",
                "apiVersion": "1.0",
                "requestID": req_id,
                "messageType": message_type,
                "data": data if data else {}
            }
            
            try:
                await self.websocket.send(json.dumps(payload))
                if not wait_for_response:
                    return {"status": "sent"}
                
                response = await self.websocket.recv()
                return json.loads(response)
            except (websockets.exceptions.ConnectionClosedError, websockets.exceptions.ConnectionClosedOK, ConnectionAbortedError) as e:
                logging.debug(f"[VTS] Connection closed during request: {e}")
                self.websocket = None # Mark as closed
                return None
            except Exception as e:
                logging.debug(f"[VTS] Error sending request: {e}")
                return None

    async def authenticate(self):
        if not self.auth_token:
            logging.debug("[VTS] No token found. Requesting new token...")
            await self.request_token()
        else:
            logging.debug("[VTS] Token found. Authenticating...")
            
            # send_request uses the lock, but we are already in connect() which might be called inside the lock 
            # if we are doing auto-reconnect. 
            # WAIT: send_request calls connect() if disconnected. 
            # connect() calls authenticate().
            # authenticate() calls send_request(). => RECURSION / DEADLOCK if send_request takes lock.
            
            # Solution: Split send_request into internal _send (no lock) and public send_request (lock).
            # But for now, let's just manually send auth request here using websocket directly to avoid recursion loop,
            # OR make send_request robust against recursion (reentrant lock? asyncio.Lock is not reentrant).
            
            # Let's use direct websocket send for authentication to avoid loop.
            
            req_id = "auth"
            payload = {
                "apiName": "VTubeStudioPublicAPI",
                "apiVersion": "1.0",
                "requestID": req_id,
                "messageType": "AuthenticationRequest",
                "data": {
                    "pluginName": VTS_PLUGIN_NAME,
                    "pluginDeveloper": VTS_PLUGIN_DEVELOPER,
                    "authenticationToken": self.auth_token
                }
            }
            
            try:
                await self.websocket.send(json.dumps(payload))
                response_raw = await self.websocket.recv()
                response = json.loads(response_raw)
                
                if response and response.get("data", {}).get("authenticated"):
                    logging.debug("[VTS] Authentication successful!")
                    self.is_authenticated = True
                else:
                    logging.debug("[VTS] Authentication failed (Token invalid?). Requesting new token...")
                    await self.request_token()
            except Exception as e:
                logging.debug(f"[VTS] Auth Error: {e}")

    async def request_token(self):
        logging.debug("[VTS] Please approve the plugin in VTube Studio...")
        
        # Same here, use direct send to avoid lock/recursion issues
        req_id = "getToken"
        payload = {
            "apiName": "VTubeStudioPublicAPI",
            "apiVersion": "1.0",
            "requestID": req_id,
            "messageType": "AuthenticationTokenRequest",
            "data": {
                "pluginName": VTS_PLUGIN_NAME,
                "pluginDeveloper": VTS_PLUGIN_DEVELOPER
            }
        }
        
        try:
            await self.websocket.send(json.dumps(payload))
            response_raw = await self.websocket.recv()
            response = json.loads(response_raw)
            
            if response and "data" in response and "authenticationToken" in response["data"]:
                token = response["data"]["authenticationToken"]
                self.save_token(token)
                logging.debug("[VTS] Token received and saved.")
                # Now authenticate with new token
                await self.authenticate()
        except Exception as e:
            logging.debug(f"[VTS] Token Request Error: {e}")
        else:
            logging.debug(f"[VTS] Token request failed: {response}")

    async def create_custom_parameter(self):
        """커스텀 립싱크 파라미터 생성"""
        if not self.is_authenticated:
            return

        logging.debug("[VTS] Creating custom parameter 'LunaLipSync' and 'AI_Speaking'...")
        
        # 1. LunaLipSync
        await self.send_request("ParameterCreationRequest", {
            "parameterName": "LunaLipSync",
            "explanation": "Parameter for AI Streamer Lip Sync",
            "min": 0.0,
            "max": 1.0,
            "defaultValue": 0.0
        })
        
        # 2. AI_Speaking (for state tracking)
        await self.send_request("ParameterCreationRequest", {
            "parameterName": "AI_Speaking",
            "explanation": "Parameter indicating if AI is speaking",
            "min": 0.0,
            "max": 1.0,
            "defaultValue": 0.0
        })

    async def send_parameter(self, name: str, value: float):
        """임의의 파라미터 값 주입"""
        if not self.is_authenticated:
            return
            
        await self.send_request("InjectParameterDataRequest", {
            "faceFound": True,
            "mode": "set",
            "parameterValues": [
                {
                    "id": name,
                    "value": value,
                    "weight": 1.0,
                }
            ]
        })

    async def set_mouth_open(self, value):
        """
        Set MouthOpen parameter (0.0 to 1.0)
        """
        if not self.is_authenticated:
            return

        # VTube Studio에서는 기본적으로 'MouthOpen' 파라미터가 입력(Input)으로 사용됨
        # 하지만 일부 모델은 'ParamMouthOpen' 등을 사용할 수 있음.
        # 가장 확실한 방법은 'MouthOpen'이라는 이름의 커스텀 파라미터를 주입하는 것임.
        # (VTS 설정 -> 모델 설정 -> 파라미터 설정에서 'MouthOpen'이 INPUT으로 설정된 파라미터를 찾아야 함)
        
        # 'MouthOpen' 파라미터에 값을 주입 (Tracking Override)
        await self.send_request("InjectParameterDataRequest", {
            "faceFound": True, # 얼굴을 인식한 것처럼 속임
            "mode": "set",
            "parameterValues": [
                {"id": "MouthOpen", "value": value, "weight": 1.0},
                {"id": "ParamMouthOpen", "value": value, "weight": 1.0} # Live2D 표준 이름도 추가
            ]
        })

    async def trigger_hotkey(self, hotkey_id_or_name):
        """
        Trigger a hotkey by ID or Name.
        """
        if not self.is_authenticated:
            return
            
        # 1. Try direct trigger (works if it's a UUID or unique name)
        await self.send_request("HotkeyTriggerRequest", {
            "hotkeyID": hotkey_id_or_name
        })
        
        # 2. If it failed (or just to be safe), find ID by Name
        hotkeys = await self.request_hotkeyList()
        if hotkeys:
            target = next((h for h in hotkeys if h.get("name") == hotkey_id_or_name), None)
            if target:
                await self.send_request("HotkeyTriggerRequest", {
                    "hotkeyID": target.get("hotkeyID")
                })
        
    async def request_hotkeyList(self):
        """
        Get list of available hotkeys
        """
        if not self.is_authenticated:
            return []
            
        res = await self.send_request("HotkeysInCurrentModelRequest", {})
        if res and "data" in res and "availableHotkeys" in res["data"]:
            return res["data"]["availableHotkeys"]
        return []

    async def close(self):
        if self.websocket:
            await self.websocket.close()

# Test logic
async def main():
    vts = VTSConnector()
    await vts.connect()
    
    if vts.is_authenticated:
        print("[VTS] Testing mouth movement...")
        for i in range(10):
            await vts.set_mouth_open(0.0)
            await asyncio.sleep(0.1)
            await vts.set_mouth_open(1.0)
            await asyncio.sleep(0.1)
        await vts.set_mouth_open(0.0)
    
    await vts.close()

if __name__ == "__main__":
    asyncio.run(main())
