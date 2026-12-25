import asyncio

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from jelly_mobile import api
from jelly_mobile.engine import EngineError
from jelly_mobile.line_login import LineRejected
from jelly_mobile.store import Store

SEC = b"\0\x20" * 16000                 # loud enough not to count as silence


class InlineEngine:
    status = "ready"
    delay = 0.0
    error = None
    asr_text = "heard"
    replies = ()

    async def asr(self, pcm, lang):
        await asyncio.sleep(self.delay)
        return self.asr_text and f"{self.asr_text}:{lang}:{len(pcm)}"

    async def mt(self, messages):
        if self.error:
            raise EngineError(self.error)
        if self.replies:
            return self.replies.pop(0)
        return f"<{messages[-1]['content']}>"


def verify(id_token):
    if not id_token.startswith("ok:"):
        raise LineRejected
    return id_token[3:], "ชื่อ " + id_token[3:]


@pytest.fixture
def env():
    store, engine = Store(":memory:"), InlineEngine()
    with TestClient(api.create_app(store, engine, verify)) as client:
        yield client, store, engine


def login(store, page):
    m = store.add_member(page, page)
    return m, {"Authorization": f"Bearer {store.issue_token(m.id)}"}


def until_done(ws):
    out = []
    while not out or out[-1]["type"] not in ("done", "error"):
        out.append(ws.receive_json())
    return out


def speak(ws, uid, mode, pcm=SEC):
    ws.send_json({"type": "start", "id": uid, "mode": mode})
    ws.send_bytes(pcm)
    ws.send_json({"type": "end", "id": uid})


@pytest.mark.parametrize("method,path", [
    ("GET", "/v1/me"), ("GET", "/v1/members"), ("POST", "/v1/invites"), ("DELETE", "/v1/members/1"),
    ("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "/"), ("GET", "/v1/auth/line")])
def test_everything_needs_a_token(env, method, path):
    client, _, _ = env
    assert client.request(method, path).status_code == 401
    assert client.request(method, path, headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_websocket_needs_a_token(env):
    client, _, _ = env
    for headers in ({}, {"Authorization": "Bearer wrong"}):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/v1/session", headers=headers):
                pass


def test_line_login_with_invite(env):
    client, store, _ = env
    _, admin = login(store, "admin")
    post = lambda **body: client.post("/v1/auth/line", json=body)  # noqa: E731
    assert post(id_token="ok:U1").status_code == 403
    code = client.post("/v1/invites", json={"page": "A"}, headers=admin).json()["code"]
    assert post(id_token="forged", invite=code).status_code == 401
    r = post(id_token="ok:U1", invite=code)
    assert r.status_code == 200 and r.json()["modes"] == ["A.1", "A.2.1", "A.2.2"]
    me = client.get("/v1/me", headers={"Authorization": f"Bearer {r.json()['token']}"}).json()
    assert me["page"] == "A"
    assert post(id_token="ok:U2", invite=code).status_code == 403


def test_bad_login_bodies(env):
    client, _, _ = env
    assert client.post("/v1/auth/line", content=b"[]").status_code == 400
    assert client.post("/v1/auth/line", json={"id_token": 5}).status_code == 400
    assert client.post("/v1/auth/line", content=b"x" * 20_000).status_code == 413


def test_only_admin_manages_members(env):
    client, store, _ = env
    admin, ah = login(store, "admin")
    b, bh = login(store, "B")
    assert client.get("/v1/members", headers=bh).status_code == 403
    assert client.post("/v1/invites", json={"page": "admin"}, headers=bh).status_code == 403
    assert client.post("/v1/invites", json={"page": "Z"}, headers=ah).status_code == 400
    assert client.delete(f"/v1/members/{admin.id}", headers=ah).status_code == 409
    assert client.delete(f"/v1/members/{b.id}", headers=ah).status_code == 200
    assert client.get("/v1/me", headers=bh).status_code == 401


@pytest.mark.parametrize("mode,kinds,lang", [
    ("A.1", ["asr", "normalized", "done"], "zh"), ("A.2.1", ["asr", "normalized", "mt", "done"], "th"),
    ("A.2.2", ["asr", "mt", "done"], "zh"), ("B.1", ["asr", "normalized", "done"], "zh"),
    ("B.2.1", ["asr", "mt", "done"], "th"), ("B.3.1", ["asr", "mt", "done"], "zh")])
def test_modes(env, mode, kinds, lang):
    client, store, _ = env
    _, h = login(store, "admin")
    with client.websocket_connect("/v1/session", headers=h) as ws:
        speak(ws, "u1", mode)
        out = until_done(ws)
    assert [m["type"] for m in out] == kinds
    assert all(m["id"] == "u1" for m in out) and out[-1]["lang"] == lang
    assert out[-1]["text"] == out[-2]["text"]
    assert out[-1]["confirm"] == mode.startswith("A")


def test_page_a_shows_the_speaker_what_will_be_said(env):
    client, store, engine = env
    _, h = login(store, "admin")
    with client.websocket_connect("/v1/session", headers=h) as ws:
        def done(mode):
            speak(ws, 1, mode)
            return until_done(ws)[-1]

        a = done("A.2.1")
        assert a["back"] == f"<{a['text']}>" and a["question"] is False
        assert done("A.1")["back"] is None                   # the result is already in their language
        assert not {"back", "question", "warn"} & set(done("B.2.1"))
        assert a["warn"] == []
        engine.asr_text = "俺这两天呕血"
        for mode in ("A.1", "A.2.1"):                        # from what was heard, before any rewriting
            assert len(done(mode)["warn"]) == 1 and "大便带血" in done(mode)["warn"][0]
        assert done("A.2.2")["warn"] == []
        engine.asr_text = "头痛几天了？"
        a = done("A.2.2")                                    # Mandarin where Thai was expected
        assert a["back"] is None and a["question"] is True
        engine.replies = ["头痛", "ปวด头", "ปวดหัว"]          # translation, mixed-up check, second check
        assert done("A.2.2")["back"] == "ปวดหัว"


def test_thai_text_skips_asr_and_other_modes_refuse_text(env):
    client, store, _ = env
    _, h = login(store, "A")
    with client.websocket_connect("/v1/session", headers=h) as ws:
        ws.send_json({"type": "text", "id": 1, "mode": "A.2.2", "text": "สวัสดี"})
        assert [m["type"] for m in until_done(ws)] == ["mt", "done"]
        ws.send_json({"type": "text", "id": 2, "mode": "A.1", "text": "x"})
        assert until_done(ws)[-1]["code"] == "audio_required"


def test_page_limits_and_bad_input(env):
    client, store, engine = env
    _, h = login(store, "B")
    with client.websocket_connect("/v1/session", headers=h) as ws:
        speak(ws, 1, "A.1")                                  # frames and end after a refusal are ignored
        assert until_done(ws)[-1]["code"] == "mode_not_allowed"
        speak(ws, 2, "B.1", b"\0" * 100)
        assert until_done(ws)[-1]["code"] == "empty"
        ws.send_text("not json")
        assert ws.receive_json()["code"] == "bad_message"
        speak(ws, 3, "B.1", SEC * (api.MAX_AUDIO_S + 1))
        assert until_done(ws)[-1]["code"] == "too_long"
        engine.asr_text = ""
        speak(ws, 4, "B.1")
        assert until_done(ws)[-1]["code"] == "empty"
        engine.asr_text = "heard"
        speak(ws, 5, "B.1")                                  # still usable after all of that
        assert until_done(ws)[-1]["type"] == "done"


def test_answers_in_order_and_busy(env):
    client, store, engine = env
    _, h = login(store, "B")
    engine.delay = 0.3
    n = api.MAX_WAITING + 3
    with client.websocket_connect("/v1/session", headers=h) as ws:
        for i in range(n):
            speak(ws, i, "B.1")
        ends = [until_done(ws)[-1] for _ in range(n)]
    done = [m["id"] for m in ends if m["type"] == "done"]
    assert done == sorted(done) and len(done) >= api.MAX_WAITING
    assert {m["code"] for m in ends if m["type"] == "error"} == {"busy"}


def test_engine_errors_reach_the_app_without_details(env):
    client, store, engine = env
    _, h = login(store, "B")
    with client.websocket_connect("/v1/session", headers=h) as ws:
        for raised, shown in (("engine_down", "engine_down"), ("ValueError", "failed")):
            engine.error = raised
            speak(ws, 1, "B.1")
            assert until_done(ws)[-1]["code"] == shown


def test_removed_member_is_cut_off_mid_connection(env):
    client, store, _ = env
    m, h = login(store, "B")
    with client.websocket_connect("/v1/session", headers=h) as ws:
        store.remove_member(m.id)
        ws.send_json({"type": "start", "id": 1, "mode": "B.1"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_connection_limit_is_released(env):
    client, store, _ = env
    _, h = login(store, "B")
    socks = [client.websocket_connect("/v1/session", headers=h) for _ in range(api.MAX_CONNECTIONS)]
    for s in socks:
        s.__enter__()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/v1/session", headers=h):
            pass
    for s in socks:
        s.__exit__(None, None, None)
    with client.websocket_connect("/v1/session", headers=h) as ws:
        speak(ws, 1, "B.1")
        assert until_done(ws)[-1]["type"] == "done"


def test_silence_is_empty(env):
    client, store, _ = env
    _, auth = login(store, "A")
    with client.websocket_connect("/v1/session", headers=auth) as ws:
        speak(ws, 1, "A.1", b"\x20\0" * 16000)
        assert until_done(ws) == [{"type": "error", "id": 1, "code": "empty"}]
