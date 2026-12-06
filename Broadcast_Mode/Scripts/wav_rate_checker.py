import argparse
from pathlib import Path
import wave
from typing import List, Tuple

def read_rate(path: Path) -> int | None:
    try:
        wf = wave.open(str(path), "rb")
        try:
            return wf.getframerate()
        finally:
            wf.close()
    except Exception:
        return None

def collect_wavs(root: Path, recursive: bool) -> List[Path]:
    return list(root.rglob("*.wav")) if recursive else list(root.glob("*.wav"))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="F:/RUN/my_voice.wav")
    ap.add_argument("--min", type=int, default=44100)
    ap.add_argument("--recursive", action="store_true")
    ap.add_argument("--show", type=int, default=200)
    args = ap.parse_args()
    root = Path(args.dir)
    wavs = collect_wavs(root, args.recursive)
    below: List[Tuple[str, int | None]] = []
    for w in wavs:
        sr = read_rate(w)
        if sr is None or sr < args.min:
            below.append((w.name, sr))
    print(f"[SUMMARY] total={len(wavs)} below_or_unknown={len(below)} min={args.min}Hz")
    for name, sr in below[: args.show]:
        print(f"{name}\t{sr if sr is not None else 'UNKNOWN'}")

if __name__ == "__main__":
    main()
