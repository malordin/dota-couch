"""What keeps the coach running when something around it fails. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/reliability.py
"""

import asyncio, inspect, json, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
import replay

D = replay.DATA
D.mkdir(parents=True, exist_ok=True)


def down(*args, **kwargs):
    raise httpx.ConnectError("OpenDota is down")


# An outdated answer while OpenDota is down: served at once, nothing raised, parsed once.
httpx.get = down
(D / "shop.json").write_text(json.dumps({"tango": {"dname": "Tango"}}))
os.utime(D / "shop.json", (0, 0))
started = time.monotonic()
first = replay.opendota("shop.json", "constants/items", 7)
assert first["tango"]["dname"] == "Tango" and time.monotonic() - started < 0.5
assert replay.opendota("shop.json", "constants/items", 7) is first, "not parsed again"
(D / "shop.json").write_text(json.dumps({"clarity": {}}))
assert "clarity" in replay.opendota("shop.json", "constants/items", 7), "a changed file is read"

# Parsed replays are stored packed; the ones from before stay readable until they are packed too.
text = "T 1000 0 100 50 0\n" * 5000
(D / "7-1.txt").write_text(text)
with replay.open_timeline(D / "7-1.txt") as f:
    assert f.read() == text
replay.pack_old_timelines()
assert (D / "7-1.txt").stat().st_size < len(text) / 5
with replay.open_timeline(D / "7-1.txt") as f:
    assert f.read() == text
replay.pack_old_timelines()  # a second pass leaves them alone
with replay.open_timeline(D / "7-1.txt") as f:
    assert f.read() == text
assert not list(D.glob("*.gz-part"))

import server  # starts the app's modules
import coach

# The model's tools run off the event loop and keep the signature the model is told about.
tools = {t.name: t for t in asyncio.run(server.server.list_tools())}
assert "names" in tools["hero_info"].inputSchema["properties"], tools["hero_info"].inputSchema
assert {"match_id", "start", "end"} <= set(tools["replay_window"].inputSchema["properties"])
assert all(inspect.iscoroutinefunction(t.fn) for t in server.server._tool_manager.list_tools())

# No import during a game; a watched match is given up on; a parse brings the replay back into the queue.
coach.pending.clear()
coach.pending["1000000001"] = {"retry": 0, "tries": 2}


def not_mine(*args):
    raise ValueError("Укажи английское имя героя: Axe")


coach.job = not_mine
coach.playing = lambda: True
coach.import_next(None)
assert coach.pending["1000000001"]["tries"] == 2
coach.playing = lambda: False
coach.import_next(None)
assert coach.pending["1000000001"]["done"] == "foreign"
coach.pending["1000000002"] = {"retry": 9e9, "tries": 7, "done": "summary"}
coach.parsed_now(1000000002)
assert coach.pending["1000000002"] == {"retry": 0, "tries": 0}
print("OK: reliability")
