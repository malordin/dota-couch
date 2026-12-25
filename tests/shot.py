"""Screenshots from the hotkey and advice after a death. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/shot.py
"""

import asyncio, io, json, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from PIL import Image
from starlette.applications import Starlette
from starlette.routing import Route

import chat
import live

asked = []


async def answer(key, question, message, queue, **kw):
    asked.append((question, message, len(kw["images"]), kw["auto"]))
    chat.running.pop(key, None)
    queue.put_nowait({"error": "нет связи"} if len(asked) == 2 else {"text": "ок"})


def png(width, height):
    out = io.BytesIO()
    Image.new("RGB", (width, height)).save(out, "PNG")
    return out.getvalue()


async def main():
    live.waiting.update(frames=[("jpg", b"1"), ("jpg", b"2")], death=time.time(), at=0)
    await live.speak_up()
    assert len(asked) == 1 and asked[0][2:] == (2, True), "two screenshots and a death are one question"
    assert "КУПИТЬ" in asked[0][1] and "КУПИТЬ" not in asked[0][0], "the instruction is not shown in the chat"
    live.waiting.update(death=time.time() - 100, at=0)
    await live.speak_up()
    assert len(asked) == 1, "an old death is forgotten"
    live.waiting.update(death=time.time(), at=0)
    await live.speak_up()
    assert asked[1][2] == 0 and live.unasked["problem"] == "нет связи", "a failure is kept for the page"
    assert not live.unasked["asking"] and not live.waiting["frames"]

    # Token verification on /live/shot and PUBLIC_URL in generated configs.
    tok = live.token()
    mini_app = Starlette(routes=[
        Route("/live/shot", live.shot, methods=["POST"]),
        Route("/live/sharex", live.sharex),
        Route("/live/config", live.config),
    ])
    chat.ready = lambda: True
    live.wake = lambda: None
    sample = png(16, 16)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mini_app), base_url="http://test") as client:
        r = await client.post("/live/shot", headers={"x-coach": "1"}, content=sample)
        assert r.status_code == 403, "missing x-token must be refused"
        r = await client.post("/live/shot", headers={"x-coach": "1", "x-token": "wrong"}, content=b"not-a-picture")
        assert r.status_code == 403, "wrong x-token must be refused before reading body"
        r = await client.post("/live/shot", headers={"x-token": tok}, content=sample)
        assert r.status_code == 403, "missing x-coach must be refused"
        r = await client.post("/live/shot", headers={"x-coach": "1", "x-token": tok}, content=sample)
        assert r.status_code == 200, f"valid shot failed: {r.status_code} {r.text}"

        os.environ.pop("PUBLIC_URL", None)
        sxcu = (await client.get("/live/sharex")).json()
        assert sxcu["Headers"] == {"x-coach": "1", "x-token": tok}, sxcu
        assert sxcu["RequestURL"] == f"http://{os.environ['HOST_IP']}:{os.environ['HOST_PORT']}/live/shot", sxcu
        cfg = (await client.get("/live/config")).text
        assert f"http://{os.environ['HOST_IP']}:{os.environ['HOST_PORT']}/gsi" in cfg, cfg

        os.environ["PUBLIC_URL"] = "https://dota.example.org/"
        sxcu = (await client.get("/live/sharex")).json()
        assert sxcu["RequestURL"] == "https://dota.example.org/live/shot", sxcu
        assert sxcu["URL"] == "https://dota.example.org", sxcu
        cfg = (await client.get("/live/config")).text
        assert '"https://dota.example.org/gsi"' in cfg, cfg
        os.environ.pop("PUBLIC_URL", None)


chat.answer = answer
assert Image.open(io.BytesIO(live.frame(png(3840, 2160)))).size == (2560, 1440), "4K is scaled down"
try:
    live.frame(b"not a picture")
    raise AssertionError("junk must be refused")
except OSError:
    pass
for _ in range(8):
    live.keep(b"x")
assert len(list(live.SHOTS.glob("*.jpg"))) == 6, "only the last frames are kept"
asyncio.run(main())
print("OK: shot")
