import time

import pytest
from starlette.testclient import TestClient

from jelly_mobile import api
from jelly_mobile.engine import NoEngine
from jelly_mobile.store import Store
from jelly_mobile.tts import FAKE_VOICES, Voices


@pytest.fixture
def client():
    store = Store(":memory:")
    voices = Voices(FAKE_VOICES)
    with TestClient(api.create_app(store, NoEngine(), voices=voices)) as c:
        c.worker = voices.get("th-fake")
        c.token = {"Authorization": f"Bearer {store.issue_token(store.add_member('b', 'B').id)}"}
        yield c


def say(c, **body):
    return c.post("/v1/tts", json=body, headers=c.token)


def test_needs_a_token(client):
    assert client.get("/v1/voices").status_code == 401
    assert client.post("/v1/tts", json={"text": "x", "voice": "th-fake"}).status_code == 401


def test_speaks(client):
    r = say(client, text="สวัสดี", voice="th-fake")
    assert r.status_code == 200 and r.headers["x-sample-rate"] == "24000"
    assert len(r.content) == pytest.approx(24000 * 0.6 * 2, rel=0.02)
    assert [v["lang"] for v in client.get("/v1/voices", headers=client.token).json()] == ["th", "zh"]


@pytest.mark.parametrize("body,status", [
    ({"text": "x", "voice": "nope"}, 404), ({"text": "x", "voice": ["a"]}, 404), ({"text": "x"}, 404),
    ({"text": " ", "voice": "th-fake"}, 400), ({"text": 5, "voice": "th-fake"}, 400),
    ({"text": "ก" * 501, "voice": "th-fake"}, 400), ({"text": "boom", "voice": "th-fake"}, 503)])
def test_refusals(client, body, status):
    assert say(client, **body).status_code == status


def test_works_after_a_failure_and_after_a_crash(client):
    for _ in range(api.MAX_SPEAKING + 1):         # failures must give their slot back
        assert say(client, text="boom", voice="th-fake").status_code == 503
    assert say(client, text="ก", voice="th-fake").status_code == 200
    client.worker.proc.kill()
    time.sleep(0.3)
    assert say(client, text="ก", voice="th-fake").status_code == 200


def test_no_voices():
    store = Store(":memory:")
    with TestClient(api.create_app(store, NoEngine())) as c:
        c.token = {"Authorization": f"Bearer {store.issue_token(store.add_member('b', 'B').id)}"}
        assert say(c, text="x", voice="th-fake").status_code == 404
        assert c.get("/healthz").status_code == 200
