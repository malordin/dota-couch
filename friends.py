"""One app process for every friend the owner let in, each with a data folder and a port of its own.

The list is written by the owner's app (the profile dialog); this service only follows it.
`python friends.py busy` tells deploy.sh whether any of them is answering right now.
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

LIST = Path(os.getenv("FRIENDS_LIST", "/activity/friends.json"))
DATA = Path("/data")


def approved():
    """Account id -> port."""
    try:
        return {int(aid): int(x["port"]) for aid, x in json.loads(LIST.read_text()).items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def start(account, port):
    data = DATA / str(account)
    data.mkdir(exist_ok=True)
    env = {**os.environ, "DOTA_ACCOUNT_ID": str(account), "DATA_DIR": str(data), "LISTEN_PORT": str(port)}
    return subprocess.Popen([sys.executable, "-Bu", "server.py"], env=env)


def follow(running, wanted):
    """Stops who is no longer let in, starts who is new or has fallen over."""
    for account, process in list(running.items()):
        if account not in wanted or process.poll() is not None:
            process.terminate()
            process.wait(timeout=30)
            del running[account]
    for account, port in wanted.items():
        if account not in running:
            running[account] = start(account, port)


def busy():
    for port in approved().values():
        try:
            if urllib.request.urlopen(f"http://127.0.0.1:{port}/busy", timeout=5).read() == b"yes":
                return True
        except OSError:
            pass  # not up: nothing to cut off
    return False


if __name__ == "__main__":
    if sys.argv[1:] == ["busy"]:
        print("yes" if busy() else "no")
    else:
        running = {}
        while True:
            follow(running, approved())
            time.sleep(3)
