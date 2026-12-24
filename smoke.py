"""Regression test for the imported Timbersaw match. Run from the allowed client."""
import json, os
from urllib.request import urlopen

base = os.getenv("DOTA_URL", "http://192.168.0.5:8765")
key = os.environ["DOTA_KEY"]  # the imported Timbersaw match this was written for
with urlopen(f"{base}/api/window?key={key}&start=2758&end=2766", timeout=10) as r:
    w = json.load(r)
assert 3.1 < w["death_windows"][0]["hard_control_seconds"] < 3.5
assert any("black_hole_pull" in e[4] for e in w["events"])
assert any(x["button"] == "Shivas_Guard" and x["status"] == "stun" for x in w["blocked_orders"])
assert any(x["status"] == "silence" for x in w["blocked_orders"])
assert {r["units"][4][5] for r in w["frames"]} == {0, 1}
print("OK: orders, control, death, vision")
