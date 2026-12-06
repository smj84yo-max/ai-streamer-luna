import sounddevice as sd
import pygame
import pygame._sdl2.audio as sdl2_audio

print("=== SoundDevice Inputs (Microphones) ===")
try:
    print(sd.query_devices())
except Exception as e:
    print(f"Error querying sounddevice: {e}")

print("\n=== Pygame/SDL2 Outputs (Speakers) ===")
try:
    pygame.init()
    pygame.mixer.init()
    print("Devices:", sdl2_audio.get_audio_device_names(False))
    pygame.quit()
except Exception as e:
    print(f"Error querying pygame: {e}")
