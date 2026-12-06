import argparse
from pathlib import Path
import subprocess
import wave

def rate(path: Path) -> int | None:
    try:
        wf = wave.open(str(path), "rb")
        try:
            return wf.getframerate()
        finally:
            wf.close()
    except Exception:
        return None

def convert(in_path: Path, target: int) -> bool:
    tmp = in_path.with_suffix(".44100.tmp.wav")
    cmd = ["ffmpeg", "-y", "-i", str(in_path), "-ar", str(target), str(tmp)]
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode != 0:
            return False
        try:
            in_path.unlink(missing_ok=True)
        except Exception:
            return False
        try:
            tmp.replace(in_path)
            return True
        except Exception:
            return False
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="F:/RUN/my_voice.wav")
    ap.add_argument("--target", type=int, default=44100)
    ap.add_argument("--recursive", action="store_true")
    args = ap.parse_args()
    root = Path(args.dir)
    files = list(root.rglob("*.wav")) if args.recursive else list(root.glob("*.wav"))
    total = len(files)
    changed = 0
    failed = 0
    for p in files:
        sr = rate(p)
        if sr is None or sr != args.target:
            ok = convert(p, args.target)
            if ok:
                changed += 1
            else:
                failed += 1
    print(f"[RESAMPLE] total={total} changed={changed} failed={failed} target={args.target}Hz")

if __name__ == "__main__":
    main()
