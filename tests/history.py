"""Live advice filing, unfiled merge, auto-reset and history endpoint. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/history.py
"""

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from starlette.applications import Starlette
from starlette.routing import Route

import chat
import gsi
import past
import live
import replay


def wipe():
    for pat in ("*.live", "*.report", "*.added", "live.chat", "journal.json", "sync-state.json"):
        for f in live.DATA.glob(pat):
            f.unlink(missing_ok=True)
    chat.reset(live.KEY)
    gsi.journal.update(match="", events=[], seen=0.0)
    gsi.game.clear()


def make_report(mid, slot, hero, start, duration, won=True):
    key = f"{mid}-{slot}"
    players = [{"hero": f"H{i}", "unit": f"npc_dota_hero_axe", "dead": []} for i in range(10)]
    players[slot]["hero"] = hero
    players[slot]["unit"] = "npc_dota_hero_mars"
    (live.DATA / f"{key}.report").write_text(json.dumps({
        "id": mid,
        "start": start,
        "duration": duration,
        "player": slot,
        "won": won,
        "score": [25, 18],
        "lead": [0],
        "swings": [],
        "fights": [],
        "players": players,
    }))
    (live.DATA / f"{key}.added").write_text(replay.ME)
    return key


async def main():
    wipe()
    now = int(time.time())

    # 1. Filing by GSI recency: <= 10 min goes to match, > 10 min or "0"/non-digits goes to unfiled.
    gsi.journal.update(match="1001", events=[], seen=now - 300)
    assert gsi.active_match(now) == "1001", "recent match within 10 minutes is active"
    gsi.archive(gsi.active_match(now), [{"role": "user", "text": "что брать?", "clock": 600, "at": now - 200}, {"role": "coach", "text": "КУПИТЬ: BKB", "at": now - 200}])
    assert (live.DATA / "1001.live").exists() and not (live.DATA / "unfiled.live").exists()

    gsi.journal.update(match="1001", events=[], seen=now - 700)
    assert gsi.active_match(now) == "", "stale match (>10 min) is no longer active"
    gsi.archive(gsi.active_match(now), [{"role": "user", "text": "кто против drow?", "clock": None, "at": now - 100}, {"role": "coach", "text": "БРАТЬ: Mars", "at": now - 100}])
    gsi.archive("0", [{"role": "user", "text": "лобби", "clock": None, "at": now - 50}, {"role": "coach", "text": "ок", "at": now - 50}])
    gsi.archive("not-digits", [{"role": "user", "text": "странный id", "clock": None, "at": now - 40}, {"role": "coach", "text": "ок", "at": now - 40}])
    unfiled = chat._read_live(live.DATA / "unfiled.live")["messages"]
    assert len(unfiled) == 6, unfiled

    # 2. Unfiled time-window merge at read time ([start - 600, start + duration + 600]), without moving files.
    key_1001 = make_report(1001, 2, "Mars", start=now - 7200, duration=1800)
    # Add an unfiled exchange inside match 1001's window, and one outside it.
    in_window = now - 7200 + 300
    out_window = now - 7200 - 1200
    gsi.archive("", [
        {"role": "user", "text": "до руны", "clock": None, "at": in_window},
        {"role": "coach", "text": "СЕЙЧАС: стой аккуратно", "at": in_window},
        {"role": "user", "text": "совсем старое", "clock": None, "at": out_window},
        {"role": "coach", "text": "не должно попасть", "at": out_window},
    ])
    merged = chat.played(key_1001)["messages"]
    texts = [m["text"] for m in merged]
    assert "до руны" in texts and "что брать?" in texts, texts
    assert "совсем старое" not in texts, texts
    assert texts.index("до руны") < texts.index("что брать?"), "sorted by wall clock"
    assert (live.DATA / "unfiled.live").exists(), "unfiled file must not be moved or deleted"
    assert len(chat._read_live(live.DATA / "unfiled.live")["messages"]) == 10, "unfiled file stays intact"
    # Asked in a bot game just before: inside the window, but no part of the real match.
    gsi.game.update(state={"match": "0"}, received=time.time())
    gsi.archive("", [{"role": "user", "text": "в лобби с ботами", "clock": None, "at": in_window}, {"role": "coach", "text": "за Riki", "at": in_window}])
    gsi.game.clear()
    assert "за Riki" not in [m["text"] for m in chat.played(key_1001)["messages"]]

    # 3. Old .live files without `at` keep working.
    old_key = make_report(999, 1, "Axe", start=now - 90000, duration=1500)
    (live.DATA / "999.live").write_text(json.dumps({
        "story": "0:00 тест",
        "messages": [
            {"role": "user", "text": "старый вопрос", "clock": 120},
            {"role": "coach", "text": "старый ответ"},
        ],
    }))
    old_played = chat.played(old_key)["messages"]
    assert [m["text"] for m in old_played] == ["старый вопрос", "старый ответ"], old_played

    # 4. Auto new chat on a new match and after 3h idle, never while busy.
    replay.store(live.DATA / "live.chat", [
        {"role": "user", "text": "из матча 1001", "match": "1001", "at": now - 60},
        {"role": "coach", "text": "ответ", "at": now - 60},
    ])
    gsi.journal.update(match="1002", events=[], seen=now)
    # Busy: must NOT reset.
    live.chat.running[live.KEY] = object()
    assert live.maybe_reset(now) is False
    assert len(chat.history(live.KEY)) == 2, "must not reset while answering"
    live.chat.running.pop(live.KEY, None)
    # Idle + different match: MUST reset.
    assert live.maybe_reset(now) is True
    assert chat.history(live.KEY) == [], "auto-reset on new match"

    # Same match, >3 hours old: MUST reset.
    replay.store(live.DATA / "live.chat", [
        {"role": "user", "text": "старый чат", "match": "1002", "at": now - 4 * 3600},
        {"role": "coach", "text": "ответ", "at": now - 4 * 3600},
    ])
    assert live.maybe_reset(now) is True
    assert chat.history(live.KEY) == [], "auto-reset after 3 hours"

    # Unfiled draft chat (<3h): GSI starting a new match must NOT wipe it.
    replay.store(live.DATA / "live.chat", [
        {"role": "user", "text": "драфт", "at": now - 120},
        {"role": "coach", "text": "бери Mars", "at": now - 120},
    ])
    assert live.maybe_reset(now) is False
    assert len(chat.history(live.KEY)) == 2

    # 5. History endpoint lists past games newest first and returns one game's messages.
    gsi.archive("2002", [{"role": "user", "text": "не импортированный", "clock": 300, "at": now - 10}, {"role": "coach", "text": "СЕЙЧАС: фарми", "at": now - 10}])
    app = Starlette(routes=[Route("/live/history", past.history_route)])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        items = (await client.get("/live/history")).json()
        mids = [x["match"] for x in items]
        assert mids[0] == "2002", f"newest first expected: {items}"
        by_id = {x["match"]: x for x in items}
        assert by_id["1001"]["hero"] == "Mars" and by_id["1001"]["key"] == key_1001 and by_id["1001"]["exchanges"] == 2
        assert by_id["2002"]["hero"] is None and by_id["2002"]["key"] is None and by_id["2002"]["exchanges"] == 1
        assert by_id["999"]["hero"] == "Axe" and by_id["999"]["key"] == old_key
        assert by_id["unfiled"]["exchanges"] == 4, by_id["unfiled"]

        res_1001 = (await client.get(f"/live/history?key={key_1001}")).json()["messages"]
        assert len(res_1001) == 4
        res_2002 = (await client.get("/live/history?match=2002")).json()["messages"]
        assert len(res_2002) == 2 and res_2002[0]["text"] == "не импортированный"

    wipe()


asyncio.run(main())
print("OK: history")
