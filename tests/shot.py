"""Screenshots from the window over the game, its cards and the advice after a death. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/shot.py
"""

import asyncio, hashlib, hmac, io, json, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from PIL import Image
from starlette.applications import Starlette
from starlette.routing import Route

import chat
import dota
import gsi
import logs
import screen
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


async def fake_read(kind, picture, slot=None):
    return "ГЕРОЙ: ?"


async def main():
    live.waiting.update(death=time.time())
    await live.speak_up()
    assert len(asked) == 1 and asked[0][2:] == (0, True), "a death is asked about once"
    assert "КУПИТЬ" in asked[0][1] and "КУПИТЬ" not in asked[0][0], "the instruction is not shown in the chat"
    live.waiting.update(death=time.time() - 100)
    await live.speak_up()
    assert len(asked) == 1, "an old death is forgotten"
    live.waiting.update(death=time.time())
    await live.speak_up()
    assert asked[1][2] == 0 and live.unasked["problem"] == "нет связи", "a failure is kept for the page"
    assert not live.unasked["asking"] and not live.waiting["death"]

    # An unprompted answer is visible while it is written, and the player can stop it.
    async def slow(key, question, message, queue, **kw):
        queue.put_nowait({"delta": "КУПИТЬ: "})
        try:
            await asyncio.sleep(30)
        finally:
            chat.running.pop(key, None)
            queue.put_nowait(None)

    chat.answer = slow
    live.waiting.update(death=time.time())
    speaking = asyncio.create_task(live.speak_up())
    await asyncio.sleep(0.2)
    assert live.unasked["asking"] and live.unasked["draft"] == "КУПИТЬ: " and live.busy()
    stopper = Starlette(routes=[Route("/live/chat", live.talk, methods=["POST"])])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=stopper), base_url="http://test") as client:
        r = await client.post("/live/chat", headers={"x-coach": "1"}, json={"cancel": True})
        assert r.status_code == 200, r.text
    await asyncio.wait_for(speaking, 5)
    assert not chat.running and not live.unasked["asking"] and not live.unasked["draft"]
    chat.answer = answer

    # Screenshots from the window over the game are remembered, not answered.
    live.dota.heroes = lambda: {"10": {"name": "npc_dota_hero_morphling", "localized_name": "Morphling"}}
    gsi.journal.update(match="9", seen=time.time(), side="dire", heroes={"npc_dota_hero_morphling": 2}, gear={}, board=None)
    assert screen.remember("hero", "ГЕРОЙ: Morphling\nПРЕДМЕТЫ: Butterfly, Manta Style") == (True, "Morphling: Butterfly, Manta Style", "Morphling")
    assert "Morphling (враг), 0:00: Butterfly, Manta Style" in screen.noted(), screen.noted()
    assert not screen.remember("hero", "ГЕРОЙ: ?\nПРЕДМЕТЫ: нет")[0] and not screen.remember("tab", "НЕТ")[0]
    gsi.game.update(state={"hero": "npc_dota_hero_morphling", "clock": 0}, received=time.time())
    gsi.journal["gear"] = {}
    assert not screen.remember("hero", "ГЕРОЙ: Morphling\nПРЕДМЕТЫ: Tango")[0] and not gsi.journal["gear"], "own gear comes from the game"
    gsi.game.clear()

    # Token verification on /live/shot and PUBLIC_URL in generated configs.
    tok = gsi.token()
    mini_app = Starlette(routes=[
        Route("/live/shot", live.shot, methods=["POST"]),
        Route("/live/config", live.config),
    ])
    real_read, live.read, chat.ready = live.read, fake_read, lambda: True
    live.wake = lambda: None
    sample = png(16, 16)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mini_app), base_url="http://test") as client:
        r = await client.post("/live/shot?kind=hero", headers={"x-coach": "1"}, content=sample)
        assert r.status_code == 403, "missing x-token must be refused"
        r = await client.post("/live/shot", headers={"x-coach": "1", "x-token": "wrong"}, content=b"not-a-picture")
        assert r.status_code == 403, "wrong x-token must be refused before reading body"
        r = await client.post("/live/shot", headers={"x-token": tok}, content=sample)
        assert r.status_code == 403, "missing x-coach must be refused"
        r = await client.post("/live/shot?kind=hero&test=1", headers={"x-coach": "1", "x-token": tok}, content=sample)
        assert r.status_code == 200, f"valid shot failed: {r.status_code} {r.text}"
        r = await client.post("/live/shot", headers={"x-coach": "1", "x-token": tok}, content=sample)
        assert r.status_code == 400, "a picture without a kind has no use any more"

        os.environ.pop("PUBLIC_URL", None)
        cfg = (await client.get("/live/config")).text
        assert f"http://{os.environ['HOST_IP']}:{os.environ['HOST_PORT']}/gsi" in cfg, cfg

        os.environ["PUBLIC_URL"] = "https://dota.example.org/"
        cfg = (await client.get("/live/config")).text
        assert '"https://dota.example.org/gsi"' in cfg, cfg
        os.environ.pop("PUBLIC_URL", None)
    live.read = real_read


chat.answer = answer
assert Image.open(io.BytesIO(live.frame(png(3840, 2160)))).size == (2560, 1440), "4K is scaled down"
try:
    live.frame(b"not a picture")
    raise AssertionError("junk must be refused")
except OSError:
    pass
asyncio.run(main())

# The download is the program with the settings after it, the way overlay/src/main.rs reads them.
screen.PROGRAM = Path("/tmp/DotaCoach.exe")
screen.PROGRAM.write_bytes(b"MZ program")
real_token, screen.token = screen.token, lambda: "secret-of-this-server"
file = asyncio.run(screen.overlay(None)).body
assert file.startswith(b"MZ program") and file.endswith(b"DOTACOACH1")
size = int.from_bytes(file[-14:-10], "little")
build = screen.build(b"MZ program")
key = screen.update_key()
assert len(key) == 64 and screen.update_key() == key, "one key for good"
assert file[-14 - size:-14] == f"url=http://127.0.0.1:8765\ntoken=secret-of-this-server\nkey={key}\nbuild={build}\n".encode()


# The program gets a newer one only when it is not the newest, and only with the token.
async def check_update():
    app = Starlette(routes=[Route("/live/update", screen.update, methods=["POST"])])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        headers = {"x-coach": "1", "x-token": "secret-of-this-server"}
        assert (await c.post("/live/update", content=build)).status_code == 403
        assert (await c.post("/live/update", content=build, headers=headers)).status_code == 204
        r = await c.post("/live/update", content="0123456789abcdef", headers=headers)
        assert r.status_code == 200 and r.content == file
        assert r.headers["x-signature"] == hmac.new(key.encode(), file, hashlib.sha256).hexdigest()


asyncio.run(check_update())
screen.token = real_token

# A test shot from the settings window is read and answered, and nothing about it is kept.
async def once(prompt, images):
    return "ГЕРОЙ: Sven\nПРЕДМЕТЫ: Blink Dagger"


async def check_test_shot():
    chat.once, chat.ready = once, lambda: True
    before = json.dumps(gsi.journal, sort_keys=True, default=str), list(screen.quiet["shots"])
    app = Starlette(routes=[Route("/live/shot", live.shot, methods=["POST"])])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        headers = {"x-coach": "1", "x-token": live.token()}
        r = await c.post("/live/shot?kind=hero&test=1", content=png(400, 120), headers=headers)
    assert r.json()["text"].startswith("ГЕРОЙ: Sven"), r.text
    assert before == (json.dumps(gsi.journal, sort_keys=True, default=str), list(screen.quiet["shots"]))


# The icons come from the CDN: here the panel is read by a stand-in, tests/panel.py checks the real reading.
real_read, real_look = screen.read, screen.look_at_panel
screen.look_at_panel = lambda *_: (None, None, None)
asyncio.run(check_test_shot())


# The hero panel: the items are what the icons showed, the model is asked only for a name the icons could not tell.
async def check_read():
    asked_model = []

    async def once(prompt, images):
        asked_model.append(prompt)
        return "ГЕРОЙ: Outworld Destroyer"

    chat.once = once
    dota.heroes = lambda: {"76": {"name": "npc_dota_hero_obsidian_destroyer", "localized_name": "Outworld Devourer"}}
    dota.items = lambda: {"blink": {"dname": "Blink Dagger"}}
    screen.look_at_panel = lambda *_: ("npc_dota_hero_obsidian_destroyer", ["blink"], "row")
    assert await screen.read("hero", b"jpg") == "ГЕРОЙ: Outworld Devourer\nПРЕДМЕТЫ: Blink Dagger" and not asked_model
    screen.look_at_panel = lambda *_: (None, ["blink"], "row")
    assert await screen.read("hero", b"jpg") == "ГЕРОЙ: Outworld Destroyer\nПРЕДМЕТЫ: Blink Dagger"
    assert len(asked_model) == 1 and "ПРЕДМЕТЫ" not in asked_model[0]
    assert screen.remembered() == {"npc_dota_hero_obsidian_destroyer": "row"}, "the name the model read is remembered by the look"
    # A guess at a hero who is not among the ten never becomes an enemy of this match.
    playing = {f"npc_dota_hero_{n}": 2 + n % 2 for n in range(10)}
    gsi.journal.update(match="9", gear={}, heroes=playing)
    kept, words, _ = screen.remember("hero", "ГЕРОЙ: Outworld Devourer\nПРЕДМЕТЫ: нет", slot=-2)
    assert not kept and "в этой катке нет" in words and not screen.unit_at(-2), words
    gsi.journal["heroes"] = {}
    gsi.journal.update(match="9", gear={})
    assert screen.remember("hero", "ГЕРОЙ: Outworld Destroyer\nПРЕДМЕТЫ: нет")[2] == "Outworld Devourer", "the game renamed the hero"
    screen.remember("hero", "ГЕРОЙ: Outworld Devourer\nПРЕДМЕТЫ: нет", slot=-6)
    assert screen.unit_at(-6) == "npc_dota_hero_obsidian_destroyer" and screen.unit_at(-5) is None


heroes, shop = dota.heroes, dota.items
asyncio.run(check_read())
dota.heroes, dota.items, screen.look_at_panel = heroes, shop, real_look


# Every screenshot is listed at once, they are read side by side, and a repeat is named instead of read.
async def check_many():
    running = []

    async def slow(kind, picture, slot=None):
        running.append(1)
        most.append(len(running))
        await asyncio.sleep(0.05)
        running.pop()
        return "ГЕРОЙ: Morphling\nПРЕДМЕТЫ: Tango"

    most = []
    screen.read, chat.ready = slow, lambda: True
    screen.quiet["shots"] = []
    app = Starlette(routes=[Route("/live/shot", live.shot, methods=["POST"])])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        headers = {"x-coach": "1", "x-token": live.token()}
        for number in range(7):
            await c.post(f"/live/shot?kind=hero&id={number}", content=png(40, 20), headers=headers)
        assert [x["state"] for x in screen.quiet["shots"]] == ["reading"] * 7 and live.busy()
        await c.post("/live/shot?same=3", headers=headers)
        assert screen.quiet["shots"][-1]["text"].startswith("Это уже читаю"), screen.quiet["shots"][-1]
        await asyncio.gather(*screen.quiet["tasks"])
        assert max(most) == 4, "four readers, no more"
        assert [x["state"] for x in screen.quiet["shots"]] == ["ok"] * 7 + ["same"]
        for _ in range(3):
            await c.post("/live/shot?same=3", headers=headers)
    assert len(screen.quiet["shots"]) == 8 and screen.quiet["shots"][-1]["text"].startswith("Morphling: уже записано")


asyncio.run(check_many())


# A portrait read once is known at the next click, and a panel left over from another one is called so.
async def check_slots():
    gsi.journal.update(match="9", seen=time.time(), side="dire", heroes={"npc_dota_hero_morphling": 2}, gear={})
    screen.quiet["shots"] = []
    text = "ГЕРОЙ: Morphling\nПРЕДМЕТЫ: Tango"
    screen.remember("hero", text, slot=3)
    assert not screen.at_slot(3), "a Radiant hero is not on the Dire side of the clock"
    screen.remember("hero", text, slot=-3)
    screen.remember("hero", text, slot=-4)
    assert screen.at_slot(-3) == "Morphling" and not screen.at_slot(-4), "one hero, one portrait"

    async def known(kind, picture, slot=None):
        assert slot == -3, "the reading knows which portrait was clicked"
        return text

    screen.read = known
    screen.take("hero", b"jpg", "7", -3)
    assert screen.quiet["shots"][-1]["text"] == "Morphling: читаю предметы", "the name is there before the reading"
    await asyncio.gather(*screen.quiet["tasks"])
    screen.again("7", -3)
    assert screen.quiet["shots"][-1]["text"].startswith("Morphling: уже записано"), screen.quiet["shots"][-1]
    screen.again("7", -5)
    assert screen.quiet["shots"][-1]["text"] == "Этого героя не видно: на панели остался Morphling"
    assert not screen.again("7", -3) and screen.again("8", -3), "a picture that is not here is asked for again"
    assert screen.slot_of("-5") == -5 and screen.slot_of("x") is None and screen.slot_of(None) is None


asyncio.run(check_slots())


# Nothing is read while heroes are being picked: there is no panel and no scoreboard yet.
async def check_draft():
    app = Starlette(routes=[Route("/live/shot", live.shot, methods=["POST"])])
    screen.quiet["shots"] = []
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        headers = {"x-coach": "1", "x-token": live.token()}
        gsi.game.update(state=None, received=time.time(), phase="DOTA_GAMERULES_STATE_HERO_SELECTION")
        for kind in ("hero", "tab"):
            r = await c.post(f"/live/shot?kind={kind}", content=png(40, 20), headers=headers)
            assert r.json() == {"skipped": "идёт выбор героев"}, r.text
        assert not screen.quiet["shots"]
        gsi.game["phase"] = "DOTA_GAMERULES_STATE_PRE_GAME"
        await c.post("/live/shot?kind=hero", content=png(40, 20), headers=headers)
        assert len(screen.quiet["shots"]) == 1
        await asyncio.gather(*screen.quiet["tasks"])
    gsi.game.update(phase="DOTA_GAMERULES_STATE_HERO_SELECTION", received=time.time() - 100)
    assert not gsi.drafting(), "a game that went silent blocks nothing"
    gsi.game.clear()


asyncio.run(check_draft())


# What the program did is collected on the server, only from the program that has the token.
async def check_client_log():
    app = Starlette(routes=[Route("/live/log", live.client_log, methods=["POST"])])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/live/log", content="чужой", headers={"x-coach": "1", "x-token": "wrong"})
        assert r.status_code == 403
        r = await c.post("/live/log", content="первая\nвторая", headers={"x-coach": "1", "x-token": live.token()})
        assert r.status_code == 200
    text = (logs.DIR / "client.log").read_text()
    assert "первая" in text and "вторая" in text and "чужой" not in text
    assert "первая" not in (logs.DIR / "server.log").read_text(), "the two logs stay apart"
    assert logs.redact("key sk-abcdefghijklmnopqrstuvwxyz0123456789 rejected") == "key <...> rejected"


asyncio.run(check_client_log())
print("OK: shot")


# The program shows a few lines over the game: a warning about an enemy's item, then the advice after a death.
def check_cards():
    dota.heroes = lambda: {
        "10": {"name": "npc_dota_hero_morphling", "localized_name": "Morphling"},
        "35": {"name": "npc_dota_hero_sniper", "localized_name": "Sniper"},
    }
    gsi.journal.update(match="9", seen=time.time(), side="dire", gear={}, events=[], news=None,
                       heroes={"npc_dota_hero_morphling": 2, "npc_dota_hero_sniper": 3})
    state = {"match": "9", "clock": 2000, "alive": True, "gold": 5000, "buyback_cost": 2000, "hero": "npc_dota_hero_sniper"}
    gsi.game.update(state=state, received=time.time(), phase="")
    chat.reset(live.KEY)
    assert live.card_now() == {}, live.card_now()
    assert [x["ago"] for x in live.enemy_gear()] == [None], "one enemy, never looked at"
    screen.remember("hero", "ГЕРОЙ: Morphling\nПРЕДМЕТЫ: Manta Style, Black King Bar")
    card = live.card_now()
    assert card["text"].startswith("У Morphling Black King Bar:") and card["seconds"] == 8, card
    assert live.enemy_gear() == [{"hero": "Morphling", "ago": 0}]
    gsi.journal["news"]["at"] -= 60
    screen.remember("hero", "ГЕРОЙ: Morphling\nПРЕДМЕТЫ: Black King Bar")
    assert live.card_now() == {}, "the same item is not news twice"
    state["gold"] = 500
    assert "не хватает 1500" in live.card_now()["text"]
    state["buyback_cooldown"] = 100
    assert live.card_now() == {}
    chat.store(chat.DATA / (live.KEY + ".chat"), [{"role": "coach", "text": "КУПИТЬ: Manta", "at": int(time.time()), "auto": True}])
    assert live.card_now()["text"] == "КУПИТЬ: Manta" and live.card_now()["seconds"] == 14
    gsi.game.clear()
    assert live.card_now() == {} and live.enemy_gear() == [], "no game, nothing over the screen"


check_cards()
print("OK: cards")
