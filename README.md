# AI Streamer Luna

A Windows desktop AI streamer built around a Tkinter control panel. It connects AI chat and speech components with OBS, Chzzk chat, audio routing, and avatar controls, with optional game-aware commentary.

## What it does

- Generates conversational responses and speech for a live stream.
- Connects to OBS for scene capture and stream overlays.
- Integrates Chzzk chat and Discord.
- Routes audio and supports avatar controls through VTube Studio.
- Includes game-aware commentary plugins and a separate Overwatch coaching mode.

## Requirements

- Windows, Python, OBS Studio with OBS WebSocket enabled, and the streaming/avatar apps you plan to connect.
- Provider API credentials for the services you enable. Store them in a local `.env` file; never commit that file.
- Install the Python packages listed in `requirements.txt`.

## Setup

1. Create a virtual environment and install dependencies:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```

2. Create a local `.env` file with the provider credentials and settings expected by `Common/config.py`.
3. Configure OBS WebSocket and any optional chat or avatar integrations.
4. Start the app from the repository root:

   ```powershell
   python -m Broadcast_Mode.run_broadcast
   ```

The integrations require separate provider accounts and may need configuration in their own applications. Review each provider's terms and API requirements before enabling it.

## Repository scope

This showcase contains application source code only. Local credentials, personal voice recordings, stream/chat logs, viewer profiles, model files, and generated audio are intentionally excluded.

## Status

Personal project. The code reflects an evolving local setup and has not been packaged as a general-purpose release.
