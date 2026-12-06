import os
import sys
import argparse
from pathlib import Path
from typing import Optional

project_root = Path(__file__).resolve().parents[2]
sys.path.append(str(project_root / "Common"))
from ai_core import AIStreamer
from config import MODEL_NAME

def annotate_emotion(streamer: AIStreamer, text: str) -> str:
    sys_prompt = "출력은 한 줄만. 형식: (감정) 대본"
    user_prompt = f"다음 한국어 대본의 감정/톤을 1~2개로 단어로 표시하고 동일한 대본 앞에 붙여라.\n대본: {text}"
    try:
        resp = streamer.client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
            max_tokens=120,
            temperature=0.2,
        )
        out = (resp.choices[0].message.content or "").strip()
        return out if out else text
    except Exception:
        return text

def transcribe_one(streamer: AIStreamer, wav_path: Path) -> Optional[str]:
    txt_path = wav_path.with_suffix(".txt")
    if txt_path.exists() and txt_path.stat().st_size > 0:
        return str(txt_path)
    raw = streamer.transcribe(wav_path)
    if not raw:
        return None
    final = annotate_emotion(streamer, raw)
    try:
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(final.strip())
        return str(txt_path)
    except Exception:
        return None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="F:/RUN/my_voice.wav")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    root = Path(args.dir)
    root.mkdir(parents=True, exist_ok=True)
    streamer = AIStreamer()
    wavs = list(root.glob("**/*.wav"))
    cnt = 0
    for p in wavs:
        if args.limit and cnt >= args.limit:
            break
        res = transcribe_one(streamer, p)
        print(f"[TRANSCRIBE] {p.name} -> {res}")
        cnt += 1

if __name__ == "__main__":
    main()
