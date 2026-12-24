"""Which matches are listed and what deleting takes with it. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/library.py
"""

import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import replay

D = replay.DATA
players = [{"account_id": replay.ACCOUNT if n == 2 else n} for n in range(10)]
(D / "1.json").write_text(json.dumps({"players": players}))
(D / "sync-state.json").write_text(json.dumps({"3": {"done": "3-0"}}))
for name in ["1-2.report", "1-2.txt", "1-2.chat", "1-6.report", "1-7.report", "1-7.added", "1.dem", "3-0.report"]:
    (D / name).write_text("Somebody")
(D / "chat" / "1-2").mkdir(parents=True, exist_ok=True)

assert replay.listed("1-2"), "own hero"
assert not replay.listed("1-6"), "the coach's look through another hero"
assert replay.listed("1-7") and not replay.own("1-7"), "added by hand, somebody else's"
assert replay.listed("3-0"), "synced, not parsed yet"

replay.remove("1-2")
left = {f.name for f in D.glob("1*")}
assert left == {"1-7.report", "1-7.added", "1.dem", "1.json"}, left
assert not (D / "chat" / "1-2").exists()
replay.remove("1-7")
assert not list(D.glob("1*")), "nothing of the match stays"
assert (D / "3-0.report").exists(), "other matches untouched"
print("OK: library")
