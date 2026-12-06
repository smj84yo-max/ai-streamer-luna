import json
import os
import queue
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from Common.chzzk_connector import ChzzkConnector


def main() -> int:
    q: queue.Queue = queue.Queue()
    bot = ChzzkConnector(input_queue=q)

    stop = threading.Event()

    def pump():
        while not stop.is_set():
            try:
                item = q.get(timeout=0.2)
            except Exception:
                continue
            try:
                if not item:
                    continue
                source = item[0]
                content = item[1] if len(item) > 1 else ""
                sender = item[2] if len(item) > 2 else ""
                amount = item[3] if len(item) > 3 else 0
                sys.stdout.write(json.dumps({"source": source, "content": content, "sender": sender, "amount": amount}, ensure_ascii=False) + "\n")
                sys.stdout.flush()
            except Exception:
                pass

    th = threading.Thread(target=pump, daemon=True)
    th.start()

    try:
        bot.run()
    finally:
        stop.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
