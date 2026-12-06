import sys
from pathlib import Path
import numpy as np
import librosa
import soundfile as sf
try:
    import noisereduce as nr
except Exception:
    nr = None

def _normalize_peak(y: np.ndarray, target_db: float = -1.0) -> np.ndarray:
    peak = float(np.max(np.abs(y))) if y.size > 0 else 0.0
    if peak <= 0.0:
        return y
    target = 10.0 ** (target_db / 20.0)
    scaled = y * (target / peak)
    return np.clip(scaled, -1.0, 1.0)

def _trim_with_margin(y: np.ndarray, sr: int, margin_s: float = 0.15) -> np.ndarray:
    yt, _ = librosa.effects.trim(y, top_db=20)
    pad = int(max(margin_s, 0.0) * sr)
    if pad > 0:
        yt = np.pad(yt, (pad, pad), mode="constant")
    return yt

def process_file(in_path: Path, out_dir: Path, prop_decrease: float = 0.78, margin_s: float = 0.15, target_db: float = -1.0) -> Path:
    y, sr = librosa.load(str(in_path), sr=None, mono=True)
    if nr is not None:
        try:
            y = nr.reduce_noise(y=y, sr=sr, prop_decrease=prop_decrease)
        except Exception:
            pass
    y = _trim_with_margin(y, sr, margin_s)
    y = _normalize_peak(y, target_db)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / in_path.name
    sf.write(str(out_path), y, sr)
    print(f"{in_path.name} 처리 완료! 하트으~~!")
    return out_path

def process_folder(input_dir: Path, output_dir: Path | None = None) -> None:
    out = output_dir or (input_dir / "clean_data")
    files = sorted(input_dir.glob("*.wav"))
    for f in files:
        try:
            process_file(f, out)
        except Exception as e:
            print(f"{f.name} 처리 실패: {e}")

if __name__ == "__main__":
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("F:/ai_streamer/ENC")
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    process_folder(base, out)
