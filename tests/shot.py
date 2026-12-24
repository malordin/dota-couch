"""Screenshots from the hotkey and advice after a death. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/shot.py
"""

import asyncio, io, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image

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
