import os
import datetime
from pathlib import Path
import json

# 로그 저장 경로 상수
LOG_ROOT = Path(r"F:\ai_streamer\chat")
DONATION_LOG_DIR = LOG_ROOT / "Donation"
PLAYER_LOG_DIR = LOG_ROOT / "player"
ADMIN_LOG_DIR = LOG_ROOT / "admin"
RULE_LOG_DIR = LOG_ROOT / "rules"

def ensure_dirs():
    """로그 디렉토리가 없으면 생성"""
    for d in [DONATION_LOG_DIR, PLAYER_LOG_DIR, ADMIN_LOG_DIR, RULE_LOG_DIR]:
        d.mkdir(parents=True, exist_ok=True)

ensure_dirs()

def log_donation(nickname: str, message: str, reply: str):
    """
    후원 로그 저장
    F:\ai_streamer\chat\Donation\donation_YYYYMMDD.txt
    """
    today = datetime.datetime.now().strftime("%Y%m%d")
    filename = DONATION_LOG_DIR / f"donation_{today}.txt"
    
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    
    content = f"[{timestamp}] [후원] {nickname}\n"
    content += f"Message: {message}\n"
    content += f"Reply: {reply}\n"
    content += "-" * 50 + "\n"
    
    try:
        with open(filename, "a", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        print(f"[Log Error] Failed to log donation: {e}")

def log_player_chat(user_id: str, message: str, reply: str, emotion: str = None):
    """
    시청자 채팅 로그 저장 (ID/닉네임 별로 파일 생성)
    F:\ai_streamer\chat\player\{user_id}.txt
    """
    # 파일명에 사용할 수 없는 문자 제거
    safe_id = "".join(c for c in user_id if c.isalnum() or c in (' ', '_', '-')).strip()
    if not safe_id:
        safe_id = "unknown_user"
        
    filename = PLAYER_LOG_DIR / f"{safe_id}.txt"
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    log_text = f"[{timestamp}]\nUser: {message}\n"
    if emotion:
        log_text += f"Luna ({emotion}): {reply}\n"
    else:
        log_text += f"Luna: {reply}\n"
    log_text += "\n"
    
    try:
        with open(filename, "a", encoding="utf-8") as f:
            f.write(log_text)
    except Exception as e:
        print(f"[Log Error] Failed to log player chat: {e}")

def log_admin_command(command: str, result: str):
    """
    관리자 명령어 로그 저장
    F:\ai_streamer\chat\admin\admin_log.txt
    """
    filename = ADMIN_LOG_DIR / "admin_log.txt"
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    content = f"[{timestamp}] ADMIN CMD: {command}\n"
    content += f"RESULT: {result}\n"
    content += "-" * 30 + "\n"
    
    try:
        with open(filename, "a", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        print(f"[Log Error] Failed to log admin command: {e}")

def log_rule_change(
    article_number: str,
    before_summary: str,
    after_summary: str,
    reason: str,
    scope: str,
    approved: bool,
):
    filename = RULE_LOG_DIR / "rule_change_log.jsonl"
    ts = datetime.datetime.now().isoformat()
    entry = {
        "timestamp": ts,
        "article_number": article_number,
        "before_summary": before_summary,
        "after_summary": after_summary,
        "reason": reason,
        "scope": scope,
        "approved": approved,
    }
    try:
        with open(filename, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[Log Error] Failed to log rule change: {e}")

def log_rollback(
    article_number: str,
    target_timestamp: str,
    applied_timestamp: str,
):
    filename = RULE_LOG_DIR / "rule_change_log.jsonl"
    ts = datetime.datetime.now().isoformat()
    entry = {
        "timestamp": ts,
        "type": "rollback",
        "article_number": article_number,
        "target_timestamp": target_timestamp,
        "applied_timestamp": applied_timestamp,
    }
    try:
        with open(filename, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[Log Error] Failed to log rollback: {e}")

def summarize_rule_changes(limit: int = 10):
    filename = RULE_LOG_DIR / "rule_change_log.jsonl"
    if not filename.exists():
        return []
    items = []
    try:
        with open(filename, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    items.append(json.loads(line))
                except Exception:
                    pass
    except Exception as e:
        print(f"[Log Error] Failed to read rule changes: {e}")
        return []
    items = items[-limit:]
    summaries = []
    for it in items:
        ts = it.get("timestamp", "")
        art = it.get("article_number", "")
        typ = it.get("type", "change")
        if typ == "rollback":
            tgt = it.get("target_timestamp", "")
            summaries.append(f"{ts}: 제{art}조 롤백 (대상 시점: {tgt})")
        else:
            before = it.get("before_summary", "")
            after = it.get("after_summary", "")
            summaries.append(f"{ts}: 제{art}조 변경 ({before} → {after})")
    return summaries

def list_rule_versions(article_number: str):
    filename = RULE_LOG_DIR / "rule_change_log.jsonl"
    if not filename.exists():
        return []
    versions = []
    try:
        with open(filename, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    it = json.loads(line)
                except Exception:
                    continue
                if it.get("article_number") != article_number:
                    continue
                if it.get("type", "change") == "rollback":
                    continue
                if not it.get("approved", False):
                    continue
                versions.append(it)
    except Exception as e:
        print(f"[Log Error] Failed to read rule versions: {e}")
        return []
    return versions
