import json
import os
import csv
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

class ConversationLogger:
    def __init__(self, log_dir: str = "logs"):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def _get_log_path(self) -> Path:
        date_str = datetime.now().strftime("%Y-%m-%d")
        return self.log_dir / f"chat_{date_str}.jsonl"

    def _get_txt_path(self) -> Path:
        date_str = datetime.now().strftime("%Y-%m-%d")
        return self.log_dir / f"chat_{date_str}.txt"

    def _get_csv_path(self) -> Path:
        date_str = datetime.now().strftime("%Y-%m-%d")
        return self.log_dir / f"chat_{date_str}.csv"

    def log_turn(self, role: str, content: str, user_id: str | None = None) -> None:
        now = datetime.now()
        entry = {
            "timestamp": now.isoformat(),
            "role": role,
            "user_id": user_id,
            "content": content
        }

        try:
            # 1. JSONL Log
            with open(self._get_log_path(), "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            
            # 2. TXT Log
            ts_str = now.strftime("%H:%M:%S")
            label = role
            if user_id:
                label = f"{role}({user_id})"
            line = f"[{ts_str}] [{label}] {content}\n"
            with open(self._get_txt_path(), "a", encoding="utf-8") as f_txt:
                f_txt.write(line)

            # 3. CSV Log
            csv_path = self._get_csv_path()
            file_exists = csv_path.exists()
            with open(csv_path, "a", newline="", encoding="utf-8-sig") as f_csv:
                writer = csv.writer(f_csv)
                if not file_exists:
                    writer.writerow(["Timestamp", "Role", "UserID", "Content"])
                writer.writerow([now.isoformat(), role, user_id if user_id else "", content])

        except Exception as e:
            print(f"[Logger 오류] 로그 저장 실패: {e}")
