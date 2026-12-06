
import asyncio
import base64
import hashlib
import json
import os
import websockets
import uuid

class OBSController:
    def __init__(self, host="127.0.0.1", port=4455, password=None):
        self.uri = f"ws://{host}:{port}"
        self.password = password
        self.websocket = None
        self.is_authenticated = False
        # self.loop = asyncio.get_event_loop() # Do not cache loop, it changes with asyncio.run()

    @property
    def is_connected(self):
        """안전하게 연결 상태를 확인"""
        if self.websocket is None:
            return False
        # websockets 버전에 따라 open 속성이 다를 수 있음
        try:
            return self.websocket.open
        except AttributeError:
            try:
                # older versions might use state
                return self.websocket.state == 1 # State.OPEN
            except:
                return False

    async def connect(self):
        try:
            self.websocket = await websockets.connect(self.uri)
            print(f"[OBS] Connected to {self.uri}")
            
            # Handshake
            hello_data = await self.websocket.recv()
            hello = json.loads(hello_data)
            
            if hello["op"] != 0: # Hello
                print("[OBS] Unexpected OpCode during Hello")
                await self.disconnect()
                return False
                
            d = hello["d"]
            rpc_version = d["rpcVersion"]
            authentication = d.get("authentication")
            
            # Identify
            identify_payload = {
                "op": 1,
                "d": {
                    "rpcVersion": rpc_version,
                    "eventSubscriptions": 0 # No events needed
                }
            }
            
            if authentication:
                if not self.password:
                    print("[OBS] Authentication required but no password provided.")
                    await self.disconnect()
                    return False
                    
                salt = authentication["salt"]
                challenge = authentication["challenge"]
                
                secret = base64.b64encode(hashlib.sha256((self.password + salt).encode("utf-8")).digest()).decode("utf-8")
                auth_response = base64.b64encode(hashlib.sha256((secret + challenge).encode("utf-8")).digest()).decode("utf-8")
                
                identify_payload["d"]["authentication"] = auth_response
                
            await self.websocket.send(json.dumps(identify_payload))
            
            # Wait for Identified
            identified_data = await self.websocket.recv()
            identified = json.loads(identified_data)
            
            if identified["op"] == 2: # Identified
                print("[OBS] Authenticated successfully")
                self.is_authenticated = True
                return True
            else:
                print(f"[OBS] Authentication failed: {identified}")
                await self.disconnect()
                return False
                
        except Exception as e:
            print(f"[OBS] Connection failed: {e}")
            await self.disconnect()
            return False

    async def disconnect(self):
        if self.websocket:
            await self.websocket.close()
            self.websocket = None
            self.is_authenticated = False

    async def get_screenshot(self, source_name="Game Capture", width=1280):
        if not self.is_authenticated:
            if not await self.connect():
                return None
                
        req_id = str(uuid.uuid4())
        request = {
            "op": 6, # Request
            "d": {
                "requestType": "GetSourceScreenshot",
                "requestId": req_id,
                "requestData": {
                    "sourceName": source_name,
                    "imageFormat": "jpg",
                    "imageWidth": width,
                    "imageCompressionQuality": 80
                }
            }
        }
        
        try:
            await self.websocket.send(json.dumps(request))
            
            while True:
                resp_data = await self.websocket.recv()
                resp = json.loads(resp_data)
                
                if resp["op"] == 7: # RequestResponse
                    if resp["d"]["requestId"] == req_id:
                        if resp["d"]["requestStatus"]["result"]:
                            return resp["d"]["responseData"]["imageData"] # base64 string (no header)
                        else:
                            print(f"[OBS] Screenshot failed: {resp['d']['requestStatus']}")
                            return None
                            
        except Exception as e:
            print(f"[OBS] Error during screenshot: {e}")
            return None
