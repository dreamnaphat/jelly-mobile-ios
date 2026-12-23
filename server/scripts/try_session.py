"""Send one utterance to a running server and print what comes back.

    JM_TOKEN=... uv run python scripts/try_session.py A.1 clip.wav      # 16 kHz mono PCM16
    JM_TOKEN=... uv run python scripts/try_session.py A.2.2 --text "ปวดหัวค่ะ"

Audio is streamed in 100 ms frames at speaking speed, like the app will do, and
times are counted from the moment the button would be released.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import wave

import websockets


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode")
    ap.add_argument("wav", nargs="?")
    ap.add_argument("--text")
    ap.add_argument("--url", default="ws://127.0.0.1:8791")
    args = ap.parse_args()
    if bool(args.wav) == bool(args.text):
        ap.error("ใส่ไฟล์ wav หรือ --text อย่างใดอย่างหนึ่ง")
    headers = {"Authorization": f"Bearer {os.environ['JM_TOKEN']}"}
    async with websockets.connect(f"{args.url}/v1/session", additional_headers=headers) as ws:
        if args.text:
            await ws.send(json.dumps({"type": "text", "id": 1, "mode": args.mode, "text": args.text}))
        else:
            with wave.open(args.wav, "rb") as w:
                if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
                    ap.error("ไฟล์ต้องเป็น 16 kHz mono PCM16")
                await ws.send(json.dumps({"type": "start", "id": 1, "mode": args.mode}))
                while frame := w.readframes(1600):
                    await ws.send(frame)
                    await asyncio.sleep(0.1)
            await ws.send(json.dumps({"type": "end", "id": 1}))
        t0 = time.perf_counter()
        async for raw in ws:
            m = json.loads(raw)
            print(f"{time.perf_counter() - t0:6.2f}s  {m}")
            if m["type"] in ("done", "error"):
                return 0 if m["type"] == "done" else 1
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
