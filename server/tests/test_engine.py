import asyncio
import os
import time

import pytest

from jelly_mobile.engine import Engine, EngineError, fake_asr_worker, fake_mt_worker


def crashing_worker(q_in, q_out):
    q_out.put(("ready", "mt"))
    q_in.get()
    os._exit(1)


def wait_ready(e):
    end = time.time() + 30
    while e.status != "ready":
        assert time.time() < end, e.status
        time.sleep(0.05)


def test_answers_go_to_the_right_caller():
    e = Engine(fake_asr_worker, fake_mt_worker)
    e.start()
    try:
        wait_ready(e)

        async def go():
            return await asyncio.gather(e.asr(b"\0" * 32000, "Thai"),
                                        *(e.mt([{"role": "user", "content": str(i)}]) for i in range(5)))
        assert asyncio.run(go()) == ["[Thai 1.0s]", "<0>", "<1>", "<2>", "<3>", "<4>"]
    finally:
        e.stop()


def test_a_dead_worker_fails_requests_instead_of_hanging():
    e = Engine(fake_asr_worker, crashing_worker)
    e.start()
    try:
        wait_ready(e)

        async def go():
            for _ in range(2):                   # the one in flight, and one after
                with pytest.raises(EngineError, match="engine_down"):
                    await asyncio.wait_for(e.mt([{"content": "x"}]), 10)
        asyncio.run(go())
        assert e.status == "down"
    finally:
        e.stop()
