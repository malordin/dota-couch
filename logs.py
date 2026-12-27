"""Verbose logs for the time of development, in /data/logs. No request headers and no tokens go in.

server.log is what the server did, client.log what the Windows programs sent about themselves,
gsi.log raw packets from the game, shots/ the last screenshots the programs sent.
"""

import logging, re, sys, time
from logging.handlers import RotatingFileHandler

from replay import DATA

DIR = DATA / "logs"
SHOTS = DIR / "shots"
KEPT_SHOTS = 60


def _file(name, file):
    handler = RotatingFileHandler(DIR / file, maxBytes=10_000_000, backupCount=4, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log = logging.getLogger(name)
    log.setLevel(logging.DEBUG)
    log.addHandler(handler)
    log.propagate = False
    return log


SHOTS.mkdir(parents=True, exist_ok=True)
logging.Formatter.converter = time.gmtime
server = _file("coach", "server.log")
client = _file("coach.client", "client.log")
game = _file("coach.game", "gsi.log")
# Failures stay visible in `docker logs` too.
_shown = logging.StreamHandler(sys.stderr)
_shown.setLevel(logging.WARNING)
server.addHandler(_shown)


def redact(text):
    """Error output of the model tools may echo a key or a token: long unbroken strings are cut out."""
    return re.sub(r"[A-Za-z0-9_\-+/=.]{32,}", "<...>", text)


def keep_shot(picture, kind):
    (SHOTS / f"{time.time_ns()}-{kind}.jpg").write_bytes(picture)
    for old in sorted(SHOTS.glob("*.jpg"))[:-KEPT_SHOTS]:
        old.unlink(missing_ok=True)
