# API ของเซิร์ฟเวอร์ (เฟส 1)

โค้ดอยู่ใน `server/src/jelly_mobile/` (`api.py`, `engine.py`, `store.py`, `modes.py`, `line_login.py`)

ทุกเส้นทางต้องส่ง `Authorization: Bearer <token>` รวมถึง WebSocket ยกเว้น `/healthz` และ `/v1/auth/line`
ไม่รับ token ใน URL · ไม่มี token หรือ token ผิดได้ 401 (WebSocket ถูกปฏิเสธตั้งแต่ต่อ)

## HTTP

| เส้นทาง | ส่ง | ได้ |
|---|---|---|
| `GET /healthz` | | `{engine: loading / ready / down}` (200 เมื่อ ready นอกนั้น 503) |
| `POST /v1/auth/line` | `{id_token, invite?}` | `{token, id, name, page, modes}` คนใหม่ต้องมี `invite` |
| `GET /v1/me` | | `{id, name, page, modes}` |
| `POST /v1/invites` (ผู้ดูแล) | `{page: "A" / "B" / "admin"}` | `{code, page, expires_at}` |
| `GET /v1/members` (ผู้ดูแล) | | `[{id, name, page}]` |
| `DELETE /v1/members/{id}` (ผู้ดูแล) | | `{removed}` |
| `GET /v1/voices` | | `[{id, name, lang, ready}]` |
| `POST /v1/tts` | `{voice, text}` (ไม่เกิน 500 ตัวอักษร) | เสียง (ดูหัวข้อ "เสียงพูด") |

สมาชิกไม่เกิน 10 คน · รหัสเชิญใช้ได้ครั้งเดียวใน 7 วัน · token อยู่ได้ 90 วัน · ลบสมาชิกแล้ว token ใช้ไม่ได้ทันที
(7 วัน, 90 วัน และหน้าผู้ดูแลเป็นค่าที่สมมติไว้ ผู้ใช้ยังไม่ได้ยืนยัน)

## เสียงพูด

`POST /v1/tts` ตอบเป็น PCM16 little-endian mono ส่งทีละช่วงระหว่างที่สร้าง อัตราสุ่มอยู่ใน header `X-Sample-Rate` (แต่ละเสียงไม่เท่ากัน)
ผิดพลาดก่อนเริ่มเสียง: 400 ข้อความ · 404 ไม่มีเสียงนี้ · 429 คนเดียวสั่งเกิน 3 ประโยคพร้อมกัน · 503 สร้างไม่สำเร็จ ถ้าพังกลางทางการเชื่อมต่อจะขาด

| id | โมเดล | Python ที่ใช้ |
|---|---|---|
| `th-zonos` | ZONOS3-Mini | `server/.venv-newtts` |
| `th-f5` | F5 / JaiTTS | `server/.venv-tts` |
| `zh-qwen` | Qwen3-TTS-0.6B | `server/.venv-newtts` |

แต่ละเสียงรันแยกโปรเซส (`tts_worker.py`) เสียงที่ไฟล์ไม่ครบจะถูกข้ามพร้อมแจ้งตอนเปิด ถ้าโปรเซสตายจะเปิดใหม่เองเมื่อมีคำขอถัดไป
`/v1/session` ยังไม่ส่งเสียงกลับเอง ให้แอปเรียก `/v1/tts` ด้วยข้อความใน `done`

## WebSocket `/v1/session`

เสียงเป็น PCM16 little-endian 16 kHz mono ส่งเป็น binary frame ทีละ ~100 ms ระหว่างที่กดปุ่ม (frame ละไม่เกิน 64 KB)

| แอปส่ง | เมื่อ |
|---|---|
| `{"type":"start","id":1,"mode":"A.2.1"}` แล้วตามด้วย binary | กดปุ่ม |
| `{"type":"end","id":1}` | ปล่อยปุ่ม |
| `{"type":"cancel","id":1}` | ทิ้งเสียงที่กำลังอัด |
| `{"type":"text","id":2,"mode":"A.2.2","text":"..."}` | ถอดเสียงไทยบนมือถือแล้ว (เฉพาะโหมดที่พูดไทย) |

`id` แอปตั้งเอง (ตัวเลขหรือข้อความ) ทุกคำตอบมี `id` เดียวกันกลับมา และตอบตามลำดับที่ส่ง

| เซิร์ฟเวอร์ส่ง | ความหมาย |
|---|---|
| `asr` `{text}` | ข้อความที่ถอดได้ |
| `normalized` `{text}` | เขียนใหม่เป็นจีนกลางแล้ว (A.1, A.2.1, B.1) |
| `mt` `{text}` | แปลแล้ว |
| `done` `{text, lang, ms}` | จบ `text` คือข้อความสุดท้ายที่ต้องพูดออกลำโพง `ms` คือเวลาบนเซิร์ฟเวอร์รวมรอคิว |
| `error` `{code}` | จบแบบไม่สำเร็จ |

`code`: `mode_not_allowed` · `audio_required` (โหมดนี้ไม่รับข้อความ) · `empty` (สั้นไปหรือไม่ได้ยินคำพูด) · `too_long` (เกิน 60 วิ, 2,000 ตัวอักษร หรือคำตอบยาวเกิน) · `busy` (ค้างเกิน 4 ประโยค) · `failed` · `engine_down` · `bad_message`

- ต่อพร้อมกันได้คนละ 3 เส้น B.2 ให้เปิดเส้นละไมค์
- แต่ละเส้นมีงานในคิวโมเดลได้ทีละ 1 ประโยค คนที่ส่งรัวจึงไม่บังคิวคนอื่น
- B.3 ใช้ได้เมื่อแอปตัดประโยคส่งมาเอง ตัวตัดประโยคต่อเนื่องเป็นงานเฟส 4 ยังไม่มี
- ไม่บันทึกเสียงหรือข้อความลง log ไฟล์เสียงชั่วคราวถูกลบหลังถอดเสร็จ

## รัน

```bash
cd server
uv run jelly-server serve                    # โมเดลจริง (แมค) ที่ 127.0.0.1:8791
uv run jelly-server serve --fake             # โมเดลจำลอง (รันบน Windows ได้)
uv run jelly-server serve --voices-only      # เฉพาะเสียงพูด ไม่โหลดโมเดลถอดเสียง/แปล
uv run jelly-server add-member ชื่อ admin     # เพิ่มสมาชิกโดยไม่ผ่าน LINE แล้วพิมพ์ token
uv run jelly-server invite A                 # สร้างรหัสเชิญ
JM_TOKEN=<token> uv run python scripts/try_session.py A.1 clip.wav
uv run pytest
```

| ตัวแปร | ค่าเริ่มต้น |
|---|---|
| `JM_LINE_CHANNEL_ID` | ไม่มี (ปิด LINE Login ไว้) |
| `JM_TH_REF`, `JM_TH_REF_TEXT`, `JM_ZH_REF`, `JM_ZH_REF_TEXT` | เสียงต้นแบบและคำที่พูดในนั้น อยู่นอก repo |
| `JM_DB` | `server/data/jelly.db` (ไม่ขึ้น git) |
| `JM_MODELS` | `/Users/dream2/projects/jelly/models` |
| `JM_ASR_MODEL` / `JM_MT_MODEL` | `qwen3-asr-1.7b-8bit` / `qwen3.6-35b-a3b-4bit` (หน้า A และ B ใช้ตัวเดียวกันไปก่อน) |

ติดตั้งเสียงใหม่ (แมค ครั้งเดียว ดาวน์โหลด ~1.4 GB):

```bash
cd server
uv venv --python 3.12 .venv-newtts && uv pip install --python .venv-newtts/bin/python mlx-audio==0.6.13 soundfile
.venv-newtts/bin/hf download mlx-community/ZONOS3-Mini --local-dir models/ZONOS3-Mini
```
