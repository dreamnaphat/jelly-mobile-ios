"""Phase 0 — round-trip time between a phone and this Mac, before any app exists.

Open the page from Safari on the iPhone (home Wi-Fi first, then 4G through the
tunnel) and it measures exactly the traffic the app will send, with no model in
the loop:

  text   a Thai sentence over WebSocket and back            (Thai -> Mandarin)
  audio  PCM16 16 kHz mono up, a short ack back            (Mandarin/Kaifeng -> ...)
         - "bulk": sent after the button is released
         - "streamed": sent in 100 ms frames while the button is held,
           timed from release
  voice  24 kHz PCM16 down, the size of a TTS reply         (if TTS runs on the Mac)

Every route is behind a token (raw-ASGI gate copied from Jelly, so the
WebSocket is gated too). The server refuses to start without one.

    uv run python bench/netbench.py                  # token from .netbench_token, created once
    uv run python bench/netbench.py --host 127.0.0.1 # loopback only

Results the page sends back are saved to bench/results/net-*.json.
"""
from __future__ import annotations

import argparse
import json
import secrets
import subprocess
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

from jelly_mobile.auth import TokenGate

HERE = Path(__file__).resolve().parent
TOKEN_FILE = HERE.parent / ".netbench_token"
RESULTS = HERE / "results"
MAX_DOWN = 1_000_000          # largest reply the page may ask for
MAX_RESULT_BODY = 512_000

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
NO_STORE = {"Cache-Control": "no-store"}


@app.get("/")
def page():
    return FileResponse(HERE / "netbench.html", headers=NO_STORE)


@app.get("/ping")
def ping():
    return JSONResponse({"ok": 1, "t": time.time()}, headers=NO_STORE)


@app.post("/results")
async def save_results(request: Request):
    body = await request.body()
    if len(body) > MAX_RESULT_BODY:
        raise HTTPException(413)
    data = json.loads(body)
    data["_saved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    data["_user_agent"] = request.headers.get("user-agent", "")
    data["_via_cloudflare"] = "cf-ray" in request.headers
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"net-{time.strftime('%Y%m%d-%H%M%S')}-{data.get('network', 'x')}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    return {"saved": path.name}


@app.websocket("/ws")
async def ws(sock: WebSocket):
    """Protocol (JSON text frames, binary frames for audio):
        {"op":"echo", ...}                     -> the same object back
        {"op":"up_begin","id"} binary... {"op":"up_end","id"}
                                               -> {"op":"up_ack","id","bytes","server_ms"}
        {"op":"down","id","bytes","chunk"}     -> binary frames, then {"op":"down_end","id"}
    """
    await sock.accept()
    up_bytes = 0
    up_first: float | None = None
    try:
        while True:
            msg = await sock.receive()
            if msg["type"] == "websocket.disconnect":
                return
            if msg.get("bytes") is not None:
                if up_first is None:
                    up_first = time.perf_counter()
                up_bytes += len(msg["bytes"])
                continue
            m = json.loads(msg.get("text") or "{}")
            op = m.get("op")
            if op == "echo":
                await sock.send_text(json.dumps(m, ensure_ascii=False))
            elif op == "up_begin":
                up_bytes, up_first = 0, None
            elif op == "up_end":
                server_ms = (time.perf_counter() - up_first) * 1000 if up_first else 0.0
                await sock.send_text(json.dumps({"op": "up_ack", "id": m.get("id"),
                                                 "bytes": up_bytes, "server_ms": server_ms}))
            elif op == "down":
                total = min(int(m.get("bytes", 0)), MAX_DOWN)
                chunk = max(256, min(int(m.get("chunk", 4800)), 65536))
                payload = secrets.token_bytes(chunk)       # incompressible, like real audio
                sent = 0
                while sent < total:
                    n = min(chunk, total - sent)
                    await sock.send_bytes(payload[:n])
                    sent += n
                await sock.send_text(json.dumps({"op": "down_end", "id": m.get("id"), "bytes": sent}))
    except WebSocketDisconnect:
        return


def _token() -> str:
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text().strip()
    tok = secrets.token_urlsafe(18)
    TOKEN_FILE.write_text(tok + "\n")
    TOKEN_FILE.chmod(0o600)
    return tok


def _lan_ip() -> str | None:
    for iface in ("en0", "en1"):
        ip = subprocess.run(["ipconfig", "getifaddr", iface], capture_output=True, text=True).stdout.strip()
        if ip:
            return ip
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8790)
    args = ap.parse_args()
    token = _token()
    print("[netbench] เปิดจาก iPhone:", flush=True)
    if args.host in ("0.0.0.0", "::"):
        ip = _lan_ip()
        if ip:
            print(f"  Wi-Fi บ้าน : http://{ip}:{args.port}/?k={token}", flush=True)
    print(f"  เครื่องนี้  : http://127.0.0.1:{args.port}/?k={token}", flush=True)
    uvicorn.run(TokenGate(app, token), host=args.host, port=args.port,
                ws_max_size=1_048_576, log_level="warning")


if __name__ == "__main__":
    main()
