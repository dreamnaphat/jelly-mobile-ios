"""Command line: run the server and manage members. See docs/api.md."""
from __future__ import annotations

import argparse
import functools
import os
import sys
import time
from pathlib import Path

from .store import PAGES, Store, StoreError

DB = Path(os.environ.get("JM_DB", Path(__file__).resolve().parents[2] / "data" / "jelly.db"))


def serve(args, store: Store) -> int:
    import uvicorn

    from . import engine as eng, tts
    from .api import create_app
    from .line_login import verify_id_token

    if args.voices_only:
        engine = eng.NoEngine()
    elif args.fake:
        print("ใช้โมเดลจำลอง: ข้อความที่ได้ไม่ใช่คำแปลจริง", flush=True)
        engine = eng.Engine(eng.fake_asr_worker, eng.fake_mt_worker)
    else:
        from . import sysinfo
        models = (eng.MODELS / eng.ASR_MODEL, eng.MODELS / eng.MT_MODEL, eng.THAI_ASR)
        for path in models:
            if not path.is_dir():
                print(f"ไม่พบโมเดล {path} (ดู docs/HANDOFF.md หรือตั้ง JM_MODELS / JM_THAI_ASR)", file=sys.stderr)
                return 2
        need = sum(map(eng.model_gb, models)) * 1.25 + 6
        st = sysinfo.memory_state()
        if st.total_gb - st.wired_gb < need * 1.3 and not args.force:
            print(f"หยุดก่อน: ต้องการ ~{need:.0f} GB แต่มีโปรแกรมล็อกความจำไว้ {st.wired_gb:.0f} จาก "
                  f"{st.total_gb:.0f} GB (ใส่ --force ถ้าจะรันต่อ)", file=sys.stderr)
            return 2
        engine = eng.Engine()

    channel = os.environ.get("JM_LINE_CHANNEL_ID")
    if not channel:
        print("ยังไม่ได้ตั้ง JM_LINE_CHANNEL_ID: เข้าระบบด้วย LINE ไม่ได้", flush=True)
    verify = functools.partial(verify_id_token, channel_id=channel) if channel else None
    engine.start()
    try:
        uvicorn.run(create_app(store, engine, verify, tts.Voices(tts.FAKE_VOICES if args.fake else tts.VOICES)), host=args.host, port=args.port,
                    ws_max_size=65_536, log_level="warning")
    finally:
        engine.stop()
    return 0


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")     # Thai on a Windows console
    ap = argparse.ArgumentParser(prog="jelly-server")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("serve", help="รันเซิร์ฟเวอร์")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8791)
    p.add_argument("--fake", action="store_true", help="ใช้โมเดลจำลอง (รันบน Windows ได้)")
    p.add_argument("--voices-only", action="store_true", help="เปิดเฉพาะเสียงพูด ไม่โหลดโมเดลถอดเสียง/แปล (ใช้ความจำน้อยกว่ามาก)")
    p.add_argument("--force", action="store_true", help="รันแม้ความจำดูไม่พอ")
    p = sub.add_parser("invite", help="สร้างรหัสเชิญ")
    p.add_argument("page", choices=PAGES)
    p = sub.add_parser("add-member", help="เพิ่มสมาชิกโดยไม่ผ่าน LINE แล้วพิมพ์ token (ใช้ทดสอบ)")
    p.add_argument("name")
    p.add_argument("page", choices=PAGES)
    sub.add_parser("members", help="ดูรายชื่อสมาชิก")
    p = sub.add_parser("remove-member", help="ลบสมาชิก")
    p.add_argument("id", type=int)
    args = ap.parse_args()

    store = Store(DB)
    try:
        if args.cmd == "serve":
            return serve(args, store)
        if args.cmd == "invite":
            code, expires = store.create_invite(args.page)
            print(f"{code}\nหมดอายุ {time.strftime('%Y-%m-%d %H:%M', time.localtime(expires))}")
        elif args.cmd == "add-member":
            print(store.issue_token(store.add_member(args.name, args.page).id))
        elif args.cmd == "members":
            for m in store.members():
                print(f"{m.id}\t{m.page}\t{m.name}")
        elif args.cmd == "remove-member" and not store.remove_member(args.id):
            print("ไม่พบสมาชิกนี้", file=sys.stderr)
            return 1
        return 0
    except StoreError as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
