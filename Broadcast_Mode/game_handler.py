from typing import Dict, Optional
from Common.game_plugin import GamePlugin
from Broadcast_Mode.plugins.overwatch_plugin import OverwatchPlugin

class GameHandler:
    def __init__(self):
        self.plugins: Dict[str, GamePlugin] = {}
        self.current_plugin: Optional[GamePlugin] = None
        
        # 플러그인 등록
        self._register_plugin("overwatch", OverwatchPlugin())
        # 추후 추가: self._register_plugin("dance", DancePlugin()) 등

    def _register_plugin(self, key: str, plugin: GamePlugin):
        self.plugins[key] = plugin
        print(f"[GameHandler] 플러그인 등록됨: {plugin.get_name()} ({key})")

    def get_plugin_names(self):
        return {key: p.get_name() for key, p in self.plugins.items()}

    def start_game(self, key: str):
        if key not in self.plugins:
            print(f"[GameHandler] 알 수 없는 게임 키: {key}")
            return

        # 이미 실행 중인 다른 게임이 있다면 중지
        if self.current_plugin and self.current_plugin.is_running():
            print(f"[GameHandler] 실행 중인 {self.current_plugin.get_name()} 중지 중...")
            self.current_plugin.stop()

        plugin = self.plugins[key]
        print(f"[GameHandler] {plugin.get_name()} 시작")
        plugin.start()
        self.current_plugin = plugin

    def stop_current_game(self):
        if self.current_plugin and self.current_plugin.is_running():
            print(f"[GameHandler] {self.current_plugin.get_name()} 중지")
            self.current_plugin.stop()
            self.current_plugin = None

    def stop_fight(self):
        if self.current_plugin and self.current_plugin.is_running():
            if hasattr(self.current_plugin, "stop_fight"):
                self.current_plugin.stop_fight()

    def update(self):
        """메인 루프에서 호출"""
        if self.current_plugin and self.current_plugin.is_running():
            self.current_plugin.update()

    def on_chat_message(self, message: str):
        """채팅 메시지를 현재 실행 중인 게임 플러그인에 전달"""
        if self.current_plugin and self.current_plugin.is_running():
            obs_cb = getattr(self, "obs_callback", None)
            if callable(obs_cb):
                try:
                    obs_cb(self.current_plugin)
                except Exception:
                    pass
            # 플러그인이 on_chat_message 메서드를 가지고 있는지 확인
            if hasattr(self.current_plugin, "on_chat_message"):
                self.current_plugin.on_chat_message(message)

    def set_obs_callback(self, callback):
        """OBS 스크린샷 및 분석 콜백 설정"""
        self.obs_callback = callback
        # 모든 플러그인에 전파 (지원하는 경우)
        for plugin in self.plugins.values():
            if hasattr(plugin, "set_obs_callback"):
                plugin.set_obs_callback(callback)

    def set_speech_callback(self, callback):
        """플러그인이 AI 발화를 요청할 때 사용할 콜백"""
        self.speech_callback = callback
        for plugin in self.plugins.values():
            if hasattr(plugin, "set_speech_callback"):
                plugin.set_speech_callback(callback)
