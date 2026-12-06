import argparse
import time

from Game_Luna.unity_bridge_agent import UnityBridgeAgent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bridge", default=r"F:/VTSGAME/chat_bridge/viewer_chat.jsonl")
    ap.add_argument("--offset", default=r"F:/VTSGAME/chat_bridge/game_luna.offset")
    ap.add_argument("--poll", type=float, default=0.25)
    ap.add_argument("--vts", action="store_true")
    args = ap.parse_args()

    agent = UnityBridgeAgent(
        bridge_path=args.bridge,
        offset_path=args.offset,
        poll_interval_sec=float(args.poll),
        enable_vts=bool(args.vts),
    )

    try:
        agent.start()
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        return 0
    finally:
        try:
            agent.stop()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())

