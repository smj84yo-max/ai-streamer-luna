import sys
import os
from pathlib import Path

# Add project root to path
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(current_dir)
sys.path.append(os.path.join(project_root, "Common"))

from tts_core import TTSEngine

def generate_hummings():
    # 1. Output Directory
    output_dir = Path(project_root) / "humming_samples"
    output_dir.mkdir(exist_ok=True)
    
    # 2. Initialize TTS Engine
    print(f"[Init] TTS Engine initializing... (Output: {output_dir})")
    tts = TTSEngine(output_dir=output_dir)
    
    # 3. List of Hummings / Sound Effects
    # Regenerate 2_pout with stronger emphasis
    humming_list = [
        ("2_pout_v2", "흥!!! (강하고 짧게)"),
        ("2_pout_v3", "흥!"),
        ("2_pout_v4", "흥!!!!")
    ]
    
    print(f"[Start] Regenerating pout samples...")
    
    # 4. Generate
    for filename, text in humming_list:
        print(f"Generating: {text} -> {filename}.wav")
        # We manually specify output path to have nice filenames
        # TTSEngine.speak_segmented generates random filenames internally usually, 
        # but we can use generate_audio directly if available or rename later.
        # TTSEngine.generate_audio is the unified interface we added recently.
        
        out_path = output_dir / f"{filename}.wav"
        
        # Using generate_audio directly for control
        try:
            result_path = tts.generate_audio(text, str(out_path))
            if result_path:
                print(f"  -> Success: {result_path}")
            else:
                print(f"  -> Failed")
        except Exception as e:
            print(f"  -> Error: {e}")

    print("\n[Done] All samples generated in:", output_dir)

if __name__ == "__main__":
    generate_hummings()
