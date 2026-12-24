"""Which stretches of a match go into the review. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/review.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import coach

# Lead by minute: a small gain at 2, a team wipe at 5 (the player away), the throw at 10, the lost base at 15.
lead = [0, 0, 0, 900, 900, 900, -1700, -1700, -1700, -1700, -1700, -8000, -8000, -8000, -8000, -8000, -20000, -20000]
report = {
    "player": 0,
    "lead": lead,
    "fights": [[130, 170], [300, 340], [600, 640], [900, 940]],
    "players": [{"dead": [[50, "x"], [620, "x"], [930, "x"]]}],
}
found = coach.key_moments(report, ended=910 - 20)
assert [m["start"] for m in found] == [38, 130, 300, 600], found
assert found[2]["gold_change"] == -2600 and not found[2]["i_died"], "a fight without the player counts"
assert found[3]["gold_change"] == -6300 and found[3]["i_died"], "the fight that lost the game"
assert all(m["start"] < 890 for m in found), "nothing after the game is decided"
print("OK: review")
