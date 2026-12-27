"""Tests for Codex rate limits endpoint and response mapping. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/limits.py
"""

import asyncio
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from starlette.applications import Starlette
from starlette.routing import Route

import coach

SAMPLE_RESULT = {
    "rateLimits": {
        "primary": {"usedPercent": 5, "windowDurationMins": 300, "resetsAt": 1798217379},
        "secondary": {"usedPercent": 95, "windowDurationMins": 10080, "resetsAt": 1798353975},
        "planType": "plus",
    },
    "rateLimitResetCredits": {
        "availableCount": 1,
        "credits": [
            {"status": "used", "expiresAt": 1798200000},
            {"status": "available", "expiresAt": 1798263060},
        ],
    },
    "accountId": "secret-account-id-must-not-leak",
    "extra": {"secret": True},
}


def make_fake_codex(directory: Path, mode: str, counter_file: Path) -> Path:
    script = directory / f"fake_codex_{mode}.py"
    code = f"""#!/usr/bin/env python3
import json, sys, time
from pathlib import Path

counter = Path({str(counter_file)!r})
n = int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(n + 1))

mode = {mode!r}
if mode == "error":
    sys.exit(1)

for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    msg = json.loads(raw)
    if msg.get("id") == 1 and msg.get("method") == "initialize":
        print(json.dumps({{"id": 1, "result": {{"ok": True}}}}), flush=True)
    elif msg.get("method") == "initialized":
        continue
    elif msg.get("id") == 2 and msg.get("method") == "account/rateLimits/read":
        if mode == "hang":
            time.sleep(30)
        elif mode == "rpc_error":
            print(json.dumps({{"id": 2, "error": {{"message": "not signed in"}}}}), flush=True)
        else:
            payload = {SAMPLE_RESULT!r}
            print(json.dumps({{"id": 2, "result": payload}}), flush=True)
        # Keep running to verify fetch_limits terminates the process.
        time.sleep(30)
"""
    script.write_text(code)
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


async def main():
    # 1. Pure mapping: only safe fields returned, no accountId, missing/null secondary works.
    mapped = coach.map_limits(SAMPLE_RESULT)
    assert set(mapped.keys()) == {"plan", "windows", "resets"}, mapped
    assert "accountId" not in json.dumps(mapped)
    assert mapped["plan"] == "plus"
    assert mapped["windows"] == [
        {"used": 5, "minutes": 300, "resetsAt": 1798217379},
        {"used": 95, "minutes": 10080, "resetsAt": 1798353975},
    ]
    assert mapped["resets"] == {"count": 1, "expiresAt": 1798263060}

    no_secondary = {
        "rateLimits": {
            "primary": {"usedPercent": 42.6, "windowDurationMins": 300, "resetsAt": 1798217379},
            "secondary": None,
            "planType": "pro",
        },
        "accountId": "secret-2",
    }
    m2 = coach.map_limits(no_secondary)
    assert m2 == {
        "plan": "pro",
        "windows": [{"used": 43, "minutes": 300, "resetsAt": 1798217379}],
        "resets": {"count": 0, "expiresAt": None},
    }, m2

    # 2. Fake codex app-server stdio handshake, caching, error/timeout handling, and guest 404.
    orig_bin = coach.CODEX_BIN
    orig_hide = os.environ.get("HIDE_LIMITS")
    app = Starlette(routes=[])
    # Mount in the same precedence order as coach.install so /personal/{op} cannot shadow /personal/limits.
    app.router.routes.insert(0, Route("/personal/{op}", coach.dashboard, methods=["GET", "POST"]))
    app.router.routes.insert(0, Route("/personal/limits", coach.limits_route))
    app.router.routes.insert(0, Route("/personal/activity", coach.activity_route))

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        counter = tmp_path / "count.txt"
        ok_bin = make_fake_codex(tmp_path, "ok", counter)
        err_bin = make_fake_codex(tmp_path, "rpc_error", counter)
        hang_bin = make_fake_codex(tmp_path, "hang", counter)

        try:
            os.environ.pop("HIDE_LIMITS", None)
            coach.CODEX_BIN = str(ok_bin)
            coach._limits_cache.update(at=0.0, data=None)

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
                r1 = await c.get("/personal/limits")
                assert r1.status_code == 200, (r1.status_code, r1.text)
                first = r1.json()
                checked = first.pop("at")
                assert checked > 0 and first == mapped
                assert "accountId" not in r1.text
                assert int(counter.read_text()) == 1

                # Cached on second call within 60s.
                r2 = await c.get("/personal/limits")
                assert r2.status_code == 200 and r2.json() == {**mapped, "at": checked}, "served from the cache"
                assert int(counter.read_text()) == 1, "expected 60s cache hit"

                # Guest flag returns 404 without running codex.
                os.environ["HIDE_LIMITS"] = "1"
                r3 = await c.get("/personal/limits")
                assert r3.status_code == 404, r3.status_code
                assert int(counter.read_text()) == 1

                # RPC error returns 503 with Russian error message.
                os.environ.pop("HIDE_LIMITS", None)
                coach.CODEX_BIN = str(err_bin)
                coach._limits_cache.update(at=0.0, data=None)
                r4 = await c.get("/personal/limits")
                assert r4.status_code == 503 and "Лимиты" in r4.text, (r4.status_code, r4.text)

            # Timeout kills hung codex process quickly.
            coach.CODEX_BIN = str(hang_bin)
            try:
                coach.fetch_limits(timeout=0.5)
                raise AssertionError("expected TimeoutError")
            except TimeoutError:
                pass
        finally:
            coach.CODEX_BIN = orig_bin
            coach._limits_cache.update(at=0.0, data=None)
            if orig_hide is None:
                os.environ.pop("HIDE_LIMITS", None)
            else:
                os.environ["HIDE_LIMITS"] = orig_hide


asyncio.run(main())
print("OK: limits")
