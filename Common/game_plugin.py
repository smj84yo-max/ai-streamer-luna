from abc import ABC, abstractmethod
import threading

class GamePlugin(ABC):
    """
    모든 게임/리액션 플러그인이 상속받아야 할 기본 인터페이스
    """
    
    @abstractmethod
    def get_name(self) -> str:
        """플러그인 이름 (GUI 표시용)"""
        pass
    
    @abstractmethod
    def is_running(self) -> bool:
        """현재 실행 중인지 여부"""
        pass

    @abstractmethod
    def start(self):
        """플러그인 실행 (별도 스레드에서 동작 권장)"""
        pass

    @abstractmethod
    def stop(self):
        """플러그인 중지"""
        pass

    def update(self):
        """메인 루프에서 호출되는 프레임 업데이트 메서드 (선택적 구현)"""
        pass
