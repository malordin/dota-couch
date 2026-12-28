"""What Dota reports about the game being played (Game State Integration): the player, the minimap, the match journal."""

import collections, json, logging, math, os, secrets, time

import chat
import coach
import dota
import habits
from replay import DATA, store


MATCH_WINDOW = 600
TOKEN_FILE = DATA / "gsi-token"
# The last thing the game told us. Memory only: it is stale a minute after a restart anyway.
game = {}
# What happened in the current match, as the game told it. Kept on disk: a restart mid-game must not lose it.
JOURNAL = DATA / "journal.json"
journal = {"match": "", "events": [], "seen": 0.0}
try:
    journal.update(json.loads(JOURNAL.read_text()))
except (OSError, ValueError):
    pass
# What the minimap showed last: fallen buildings by side and where enemy heroes were. Memory only: the next packet refills it.
map_now = {"match": "", "fallen": None, "spotted": {}, "kills": []}
LANES = (("top", "топ"), ("mid", "мид"), ("bot", "бот"))
# (unit name after the side, what players call it, how many there are)
BUILDINGS = [
    *((f"tower{n}_{lane}", f"T{n} {name}", 1) for lane, name in LANES for n in (1, 2, 3)),
    ("tower4", "обе T4", 2),
    *((f"{kind}_rax_{lane}", f"казарма {word} {name}", 1)
      for lane, name in LANES for kind, word in (("melee", "ближняя"), ("range", "дальняя"))),
]
# (clock, ultimates and saving items the player could have pressed) for the last seconds, to judge a death.
recent = collections.deque(maxlen=60)
# Since which second of the game each ultimate has been waiting to be pressed.
idle = {}


def token():
    if not TOKEN_FILE.exists():
        TOKEN_FILE.write_text(secrets.token_hex(16))
        TOKEN_FILE.chmod(0o600)
    return TOKEN_FILE.read_text().strip()


def base_url():
    public = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
    return public or "http://" + os.environ["HOST_IP"] + ":" + os.environ["HOST_PORT"]


def nearby(data):
    """Heroes within fighting range of the player by the minimap, as (enemies, allies). None without it."""
    hero, icons = data.get("hero") or {}, data.get("minimap")
    if not icons or "xpos" not in hero:
        return None
    enemies, allies = set(), set()
    for x in icons.values():
        unit = str(x.get("unitname", ""))
        if not unit.startswith("npc_dota_hero_") or unit == hero.get("name"):
            continue
        if math.dist((x.get("xpos", 0), x.get("ypos", 0)), (hero["xpos"], hero.get("ypos", 0))) > 1600:
            continue
        if x.get("image") == "minimap_enemyicon":
            enemies.add(unit)
        elif x.get("image") in ("minimap_herocircle", "minimap_heroinvis"):
            allies.add(unit)
    return sorted(enemies), sorted(allies)  # lists: the state goes to the page as JSON


def summarize(data):
    """The part of a game state payload worth showing. None while the player isn't in a match."""
    hero, me, area = data.get("hero") or {}, data.get("player") or {}, data.get("map") or {}
    if not str(hero.get("name", "")).startswith("npc_dota_hero_"):
        return None
    slots = data.get("items") or {}

    def names(prefix, numbers=range(9)):
        found = [(slots.get(f"{prefix}{n}") or {}).get("name", "empty") for n in numbers]
        return [x for x in found if x != "empty"]

    kit = {}
    for a in (data.get("abilities") or {}).values():
        if isinstance(a, dict) and a.get("name") and not a["name"].startswith(("plus_", "seasonal_")):
            level, cooldown = a.get("level", 0), a.get("cooldown", 0)
            kit[a["name"]] = {"level": level, "cooldown": cooldown}
            if a.get("ultimate") and not a.get("passive"):
                kit[a["name"]]["ultimate"] = True
                kit[a["name"]]["ready"] = bool(level and not cooldown and a.get("can_cast"))

    mine, theirs = "radiant_score", "dire_score"
    if me.get("team_name") == "dire":
        mine, theirs = theirs, mine
    return dict(
        match=str(area.get("matchid", "")),
        near=nearby(data),
        clock=area.get("clock_time", 0),
        score=[area.get(mine, 0), area.get(theirs, 0)],
        hero=hero["name"],
        level=hero.get("level", 0),
        alive=hero.get("alive", True),
        health_percent=hero.get("health_percent", 100),
        mana=hero.get("mana", 0),
        control=[x for x in ("stunned", "silenced", "hexed") if hero.get(x)],
        # Saving items that could be pressed right now; the backpack can't be used.
        ready_items=[
            item["name"]
            for n in range(6)
            if (item := slots.get(f"slot{n}") or {}).get("name") in habits.ITEM_NAMES
            and item.get("can_cast") and not item.get("cooldown")
        ],
        # Saving items already spent. Damage locks Blink for 3 s, that is not a use.
        cooling=[
            item["name"]
            for n in range(6)
            if (item := slots.get(f"slot{n}") or {}).get("name") in habits.ITEM_NAMES
            and item.get("cooldown", 0) > 3
        ],
        respawn=hero.get("respawn_seconds", 0),
        kills=me.get("kills", 0),
        deaths=me.get("deaths", 0),
        assists=me.get("assists", 0),
        last_hits=me.get("last_hits", 0),
        gold=me.get("gold", 0),
        gpm=me.get("gpm", 0),
        xpm=me.get("xpm", 0),
        buyback_cost=hero.get("buyback_cost", 0),
        # The game sends the game_time at which the buyback returns and keeps it after that, not the seconds left.
        buyback_cooldown=max(0, (hero.get("buyback_cooldown") or 0) - area.get("game_time", 0)),
        items=names("slot"),
        backpack=names("slot", range(6, 9)),  # the last ones of items: they do nothing from there
        stash=names("stash"),
        neutral=names("neutral"),
        scepter=bool(hero.get("aghanims_scepter")),
        shard=bool(hero.get("aghanims_shard")),
        moon_shard_eaten="modifier_item_moon_shard_consumed" in (hero.get("permanent_buffs") or {}),
        abilities=kit,
    )


def died(old, new):
    """A death, not the Aegis bringing the hero straight back: that one costs no death."""
    aegis = "item_aegis" in old["items"] and new["deaths"] == old["deaths"]
    return old["alive"] and not new["alive"] and not aegis


def button(name):
    """Whether an ultimate is something to press in a fight. Traps and the like are ready all the time."""
    return dota.cooldown(name) >= 30


def valid_match(match):
    s = str(match or "")
    return s if s.isdigit() and s != "0" else ""


def active_match(now=None):
    """The match GSI reported recently enough (<= 10 min) to receive new questions."""
    now = time.time() if now is None else now
    m = valid_match(journal.get("match"))
    seen = float(journal.get("seen") or 0)
    return m if m and 0 <= now - seen <= MATCH_WINDOW else ""


def archive(match, messages=()):
    """Everything said and seen in one match, kept for the review afterwards."""
    m = valid_match(match)
    now = int(time.time())
    stamped = [{"at": now, **msg} if "at" not in msg else dict(msg) for msg in messages]
    if not m:
        if not stamped:
            return
        state, age = current()
        if state and state["match"] == "0" and age < 45:
            stamped = [{**msg, "lobby": True} for msg in stamped]  # a bot game or a demo: part of no real match
        path = DATA / "unfiled.live"
        kept = chat._read_live(path)
        kept["messages"] = (kept["messages"] + stamped)[-400:]  # one file for everything: it only grew
        store(path, kept)
        return
    path = DATA / f"{m}.live"
    kept = chat._read_live(path)
    if m == journal["match"]:
        kept["story"] = story()
    kept["messages"] += stamped
    store(path, kept)


def import_match():
    """The match the game last talked about: Steam's own list can lag behind it."""
    state, age = current()
    if journal["match"].isdigit() and (state is None or age > 60):
        coach.queue(int(journal["match"]))


def track(old, new):
    """Turns two consecutive states into journal events and saves them."""
    if new["match"] != journal["match"]:
        journal.update(match=new["match"], events=[], side="", nick="", heroes={}, picked=[], gear={}, board=None, news=None)
        recent.clear()
        idle.clear()
    if old and old["match"] != new["match"]:
        old = None
    clock, events, found = new["clock"], journal["events"], []
    ready = [name for name, a in new["abilities"].items() if a.get("ready")]
    # Only a press ends the waiting: a stun or a death does not.
    for name, a in new["abilities"].items():
        if a.get("cooldown") or not a.get("level"):
            idle.pop(name, None)
        elif name in ready and button(name):
            idle.setdefault(name, clock)
    if old:
        if died(old, new):
            moments = {at: (ults, items) for at, ults, items, _ in recent if 0 <= clock - at <= 6}
            around = [near for at, _, _, near in recent if near and 0 <= clock - at <= 6]
            # Two free seconds with the button ready: a single one is not enough to blame anyone.
            ults, items = (
                [name for name, seconds in collections.Counter(x for m in moments.values() for x in m[n]).items()
                 if seconds >= 2]
                for n in (0, 1)
            )
            # Ready some seconds ago but pressed before dying is not a missed button.
            items = [x for x in items if x not in new["cooling"]]
            ults = [x for x in ults if not new["abilities"].get(x, {}).get("cooldown")]
            death = {"kind": "death", "ults": [name for name in ults if button(name)]}
            if around:
                death["enemies"], death["allies"] = (sorted(set().union(*(near[n] for near in around))) for n in (0, 1))
            if items:
                death["items"] = items
            if any(e["kind"] == "death" and clock - e["clock"] <= 120 for e in events):
                death["again"] = True
            found.append(death)
        for name, a in new["abilities"].items():
            before = old["abilities"].get(name, {})
            if a.get("ultimate") and a["level"] and a["cooldown"] and before.get("cooldown") == 0 and button(name):
                found.append({"kind": "cast", "name": name})
        carried = set(old["items"] + old["stash"])
        gained = [x for x in new["items"] + new["stash"] if x not in carried]
        if gained:
            shop, logged = dota.items(), {e.get("name") for e in events}
            found += [
                {"kind": "item", "name": x}
                for x in gained
                if x not in logged and not x.startswith("item_recipe")
                and shop.get(x.removeprefix("item_"), {}).get("cost", 0) >= 900
            ]
    last = next((e["clock"] for e in reversed(events) if e["kind"] == "score"), None)
    if clock > 0 and (last is None or clock - last >= 120):
        found.append({"kind": "score", "score": new["score"]})
    free = new["alive"] and not set(new["control"]) - {"silenced"}
    recent.append((clock, ready if new["alive"] and not new["control"] else [], new["ready_items"] if free else [],
                   new["near"] if new["alive"] else None))
    if found:
        logging.getLogger("coach").info("журнал %s: %s:%02d %s", new["match"], clock // 60, clock % 60, found)
        events += [{"clock": clock, **e} for e in found]
        del events[:-150]
        store(JOURNAL, journal)
        archive(journal["match"])


OBJECTIVES = {"roshan_killed": "roshan", "aegis_picked_up": "aegis", "aegis_denied": "denied"}
AEGIS = 300  # seconds it lasts


def objectives(data, match):
    """Roshan and the Aegis into the journal, from the game's own events. The game repeats them for a while."""
    events, area_now, side = data.get("events"), data.get("map") or {}, journal.get("side")
    if match != journal["match"] or not side or not isinstance(events, list):
        return
    found = []
    for event in events:
        kind = OBJECTIVES.get(event.get("event_type")) if isinstance(event, dict) else None
        if not kind:
            continue
        clock = int(event.get("game_time", 0) - area_now.get("game_time", 0) + area_now.get("clock_time", 0))
        known = journal["events"] + found
        if any(e["kind"] == kind and abs(e["clock"] - clock) <= 3 for e in known):
            continue
        entry = {"clock": clock, "kind": kind}
        if kind == "roshan":
            entry["ours"] = event.get("killed_by_team") == side
        elif kind == "aegis":
            # The killers pick it up, unless it was snatched. Without the kill at hand: the first five are Radiant.
            kill = next((e for e in reversed(known) if e["kind"] == "roshan"), None)
            entry["ours"] = (kill["ours"] != bool(event.get("snatched")) if kill
                             else (event.get("player_id", 0) < 5) == (side == "radiant"))
        found.append(entry)
    if found:
        logging.getLogger("coach").info("журнал %s: %s", match, found)
        journal["events"] = sorted(journal["events"] + found, key=lambda e: e["clock"])[-150:]
        store(JOURNAL, journal)
        archive(match)


def minute(clock):
    return f"{clock // 60}:{clock % 60:02d}"


def latest(kind):
    return next((e for e in reversed(journal["events"]) if e["kind"] == kind), None)


def roshan():
    """Who holds the Aegis and when Roshan died, for the model."""
    state, age = current()
    if not state or age >= 45:
        return ""
    clock, lines = state["clock"], []
    aegis, kill = latest("aegis"), latest("roshan")
    if aegis and 0 <= clock - aegis["clock"] < AEGIS:
        lines.append(
            f"AEGIS {'у наших' if aegis['ours'] else 'у врагов'}: взят в {minute(aegis['clock'])}, пропадёт в "
            f"{minute(aegis['clock'] + AEGIS)}, раньше только если носителя убьют (этого игра не говорит)."
        )
    # Since 7.42 every death shortens the next wait, down to 5 minutes: the game gives no exact time.
    if kill and 0 <= clock - kill["clock"] < 660:
        lines.append(
            f"ROSHAN убит {'нашими' if kill['ours'] else 'врагами'} в {minute(kill['clock'])}. Вернётся не раньше чем "
            "через 5 минут после этого и не позже чем через 11, точное время неизвестно."
        )
    return "\n".join(lines)


def heroes_in_words(units):
    if not units:
        return "никого"
    names = {x["name"]: x["localized_name"] for x in dota.heroes().values()}
    return ", ".join(names.get(u, u) for u in units)


def story():
    """The journal in words, for the coach."""
    lines = []
    for e in journal["events"]:
        if e["kind"] == "death":
            names = ", ".join(
                [*map(dota.ability_name, e["ults"]), *(habits.ITEM_NAMES[x] for x in e.get("items", []))]
            )
            text = "умер" + (f", а {names} так и остался готов (перед смертью было время без контроля)" if names else "")
            if "enemies" in e:
                text += f"; рядом перед смертью по миникарте: враги {heroes_in_words(e['enemies'])}, свои {heroes_in_words(e['allies'])}"
        elif e["kind"] == "cast":
            text = "применил " + dota.ability_name(e["name"])
        elif e["kind"] == "item":
            text = "получил " + dota.items().get(e["name"].removeprefix("item_"), {}).get("dname", e["name"])
        elif e["kind"] in ("roshan", "aegis"):
            did = "Roshan убили" if e["kind"] == "roshan" else "Aegis взяли"
            text = f"{did} {'свои' if e['ours'] else 'враги'}"
        elif e["kind"] == "denied":
            text = "Aegis уничтожен"
        else:
            text = f"счёт {e['score'][0]}:{e['score'][1]} (свои:враги)"
        sign, seconds = "-" if e["clock"] < 0 else "", abs(e["clock"])
        lines.append(f"{sign}{seconds // 60}:{seconds % 60:02d} {text}")
    return "Журнал этой катки из самой игры:\n" + "\n".join(lines) if lines else ""


def unpressed():
    """The ultimates that have been ready for a while, for the coach: the game itself says only "ready"."""
    state, age = current()
    if not state or age >= 45 or not state.get("alive"):
        return ""
    lines = [
        f"{dota.ability_name(name)} готов и не нажат уже {waited // 60} мин {waited % 60} с"
        for name, since in idle.items()
        # Short ultimates are also kept as a way out (Shadow Dance): holding one is no mistake.
        if (waited := state["clock"] - since) >= 45 and dota.cooldown(name) >= 45
    ]
    return "Ульт простаивает: " + "; ".join(lines) + "." if lines else ""


def alert():
    """What the coach says without being asked: an item an enemy got, a death, the start, a saving item, the buyback."""
    state, age = current()
    if not state or age >= 45:
        return None
    clock, match = state["clock"], journal["match"]
    told = habits.current()["list"]
    known = {h["id"]: h for h in told}
    say = lambda ident, text: {"id": f"{match}-{ident}", "text": text}
    news = journal.get("news")
    if news and time.time() - news["at"] < 30:
        return say(news["id"], news["text"])
    # Their ancient has nothing in front of it and several of them were just killed: this is where games are ended.
    # The game tells the score only, a buyback brings one back unseen: hence the "if".
    killed, lost = kills_within(40)
    # An even trade is no window: with half of the own team gone too, nobody is left to take it.
    if killed >= 3 and killed - lost >= 2 and state.get("alive") and ALL_T4 in fallen(theirs=True):
        return say(f"throne-{clock // 120}", f"Убили {killed}, а их трон открыт. Если не выкупаются, все бьют трон.")
    aegis = latest("aegis")
    if aegis:
        since, until = clock - aegis["clock"], minute(aegis["clock"] + AEGIS)
        if 0 <= since <= 30:
            return say(f"aegis-{aegis['clock']}", f"Aegis у наших до {until}: идите ломать." if aegis["ours"]
                       else f"Aegis у врагов до {until}: носителя придётся убить дважды.")
        if not aegis["ours"] and AEGIS <= since <= AEGIS + 30:
            return say(f"aegis-gone-{aegis['clock']}", "Aegis врагов больше нет: пять минут прошли.")
    death = latest("death")
    if death and 0 <= clock - death["clock"] <= 60:
        parts, habit = [], None
        if death["ults"]:
            name = dota.ability_name(death["ults"][0])
            parts.append(f"Умер, а {name} был готов. Когда враг уже на тебе, сначала ульт, потом всё остальное.")
            habit = known.get("ult")
        elif death.get("items"):
            item = death["items"][0]
            parts.append(f"Умер с готовым {habits.ITEM_NAMES[item]}.")
            habit = next((h for h in told if h["id"].startswith("save:") and item == habits.SAVES[h["id"][5:]][0]), None)
        foes, friends = len(death.get("enemies", ())), len(death.get("allies", ()))
        # The same measure as the habit: alone against two, or two fewer.
        if foes >= 2 and (not friends or foes - friends >= 3):
            parts.append(f"Поймали в меньшинстве: врагов рядом {foes}, своих {friends}.")
            habit = habit or known.get("outnumbered")
        if death.get("again"):
            parts.append("Вторая смерть за две минуты: не возвращайся туда же.")
            habit = habit or known.get("again")
        if habit:
            parts.append("Это не в первый раз: " + habit["stat"] + ".")
        if parts:
            return say(death["clock"], " ".join(parts))
    if told and clock <= 60:
        return say("start", "На эту катку: " + " ".join(h["remind"] for h in told[:2]))
    for e in reversed(journal["events"]):
        if e["kind"] == "item" and 0 <= clock - e["clock"] <= 30:
            for name, (item, label) in habits.SAVES.items():
                if e["name"] == item and "save:" + name in known:
                    return say(item, f"{label} есть. " + known["save:" + name]["remind"])
    # Late in the game a death without the buyback can end it. The id changes every four minutes: not more often.
    short = state.get("buyback_cost", 0) - state.get("gold", 0)
    if clock >= 30 * 60 and state.get("alive") and not state.get("buyback_cooldown") and short > 0:
        return say(f"buyback-{clock // 240}", f"На выкуп не хватает {short} золота: умрёшь сейчас, не откупишься.")
    # Gold that only lies in the pocket fights nobody. Once in five minutes at most.
    spare = -short
    if clock >= 35 * 60 and state.get("alive") and spare >= 4000:  # about what Black King Bar costs
        return say(f"rich-{clock // 300}", f"Сверх выкупа лежит {spare} золота: потрать до следующей драки.")
    return None


# What changes a fight when an enemy gets it, and what to do about it. Old mechanics, not patch numbers.
THREATS = {
    "Black King Bar": "магия и контроль по нему не пройдут, пережди и бей после",
    "Blink Dagger": "может прыгнуть первым, не стой впереди",
    "Orchid Malevolence": "сайленс: один не ходи, держи Eul или Manta",
    "Bloodthorn": "сайленс и криты: один не ходи, держи Eul или Manta",
    "Scythe of Vyse": "хекс: нажимай Black King Bar до него",
    "Silver Edge": "ходит в инвизе и отключает пассивки, нужны Dust",
    "Shadow Blade": "ходит в инвизе, нужны Dust",
    "Butterfly": "физ мажет, нужен Monkey King Bar",
    "Ghost Scepter": "от атак уходит в призрака, добивай магией",
    "Nullifier": "снимает Ghost и Glimmer, на них не надейся",
    "Linken's Sphere": "сначала сбей Linken's дешёвым кастом",
    "Blade Mail": "под Blade Mail не бей в полную",
    "Refresher Orb": "ульт будет дважды, не считай его потраченным",
}


def threat(unit, hero, items, before):
    """Says once that an enemy has got something that changes a fight."""
    own = {"radiant": 2, "dire": 3}.get(journal.get("side"))
    team = (journal.get("heroes") or {}).get(unit)
    fresh = [x for x in items if x in THREATS and x not in before]
    if own and team and team != own and fresh:
        journal["news"] = {
            "at": time.time(), "id": f"{unit}-{fresh[0]}",
            "text": " ".join(f"У {hero} {x}: {THREATS[x]}." for x in fresh[:2]),
        }


def note(data, match):
    """The player's side and nick, and the heroes the minimap has shown. The draft has these before there is a hero."""
    if not match or match != journal["match"]:
        return
    me = data.get("player") or {}
    side = me.get("team_name")
    side = side if side in ("radiant", "dire") else journal.get("side", "")
    seen = dict(journal.get("heroes") or {})
    picked = set(journal.get("picked") or [])
    for icon in (data.get("minimap") or {}).values():
        unit = str(icon.get("unitname", "")) if isinstance(icon, dict) else ""
        if not unit.startswith("npc_dota_hero_"):
            continue
        # Before the map the game shows all ten heroes as plain circles, all under one team number.
        if icon.get("image") == "minimap_plaincircle":
            # A hero someone only hovered sits in the very middle and is not in the game.
            if (icon.get("xpos"), icon.get("ypos")) != (0, 0):
                picked.add(unit)
        elif icon.get("team") in (2, 3):
            seen[unit] = icon["team"]
    # With the own five known, the rest of the ten are the enemies, seen in the game or not.
    own = {"radiant": 2, "dire": 3}.get(side)
    if own and sum(team == own for team in seen.values()) == 5:
        seen.update({unit: 5 - own for unit in picked - seen.keys()})
    known = dict(side=side, nick=str(me.get("name") or journal.get("nick", ""))[:40], heroes=seen, picked=sorted(picked))
    if any(journal.get(k) != v for k, v in known.items()):
        journal.update(known)
        store(JOURNAL, journal)


def area(x, y, side):
    """A spot of the map in words. The bases are bottom left (Radiant) and top right, the river runs across them."""
    if x < -3900 and y < -3400 or x > 3500 and y > 3000:
        return "база " + ("Radiant" if x < 0 else "Dire")
    if x < -5500 or y > 5500:
        return "топ"
    if x > 5500 or y < -5500:
        return "бот"
    if abs(x - y) < 1200:
        return "мид"
    half = "сверху" if y > x else "снизу"
    if abs(x + y) < 1500:
        return "река " + half
    radiant = x + y < 0
    return ("наш лес " if radiant == (side == "radiant") else "их лес ") + half


def look_at_map(data, match):
    """Keeps what the minimap shows: which buildings are gone and where enemy heroes are."""
    if map_now["match"] != match:
        map_now.update(match=match, fallen=None, spotted={}, kills=[])
    icons = [x for x in (data.get("minimap") or {}).values() if isinstance(x, dict)]
    standing = collections.Counter(str(x.get("unitname", "")) for x in icons)
    # Both ancients on it: a whole picture, not an older config without the minimap.
    if standing["npc_dota_goodguys_fort"] and standing["npc_dota_badguys_fort"]:
        map_now["fallen"] = {
            side: [
                "одна из двух T4" if count == 2 and standing[f"npc_dota_{team}_{unit}"] else label
                for unit, label, count in BUILDINGS if standing[f"npc_dota_{team}_{unit}"] < count
            ]
            for side, team in (("radiant", "goodguys"), ("dire", "badguys"))
        }
    clock = (data.get("map") or {}).get("clock_time", 0)
    # The game never says which enemy is dead, only the score: the last 100 s are about a late game respawn.
    side, area_now = journal.get("side"), data.get("map") or {}
    kills, lost = area_now.get(f"{side}_score"), area_now.get({"radiant": "dire_score", "dire": "radiant_score"}.get(side))
    if kills is not None:
        map_now["kills"] = [k for k in map_now["kills"] if clock - k[0] <= 100] + [(clock, kills, lost or 0)]
    for x in icons:
        unit = str(x.get("unitname", ""))
        if x.get("image") == "minimap_enemyicon" and unit.startswith("npc_dota_hero_"):
            map_now["spotted"][unit] = (clock, x.get("xpos", 0), x.get("ypos", 0))


ALL_T4 = "обе T4"


def fallen(theirs):
    """The buildings the player's side or the enemy has lost, as far as the minimap has shown."""
    side = journal.get("side")
    if not side or not map_now["fallen"] or map_now["match"] != active_match():
        return []
    return map_now["fallen"][{"radiant": "dire", "dire": "radiant"}[side] if theirs else side]


def kills_within(seconds):
    """(enemy heroes killed, own lost) in the last seconds, by the score."""
    found = map_now["kills"]
    if not found:
        return 0, 0
    _, kills, lost = next(k for k in found if k[0] >= found[-1][0] - seconds)
    return found[-1][1] - kills, found[-1][2] - lost


def seen_on_map():
    """Fallen buildings and where the enemies were last seen, in words for the model."""
    side, match = journal.get("side"), active_match()
    if not side or not match or map_now["match"] != match:
        return ""
    lines = []
    if map_now["fallen"]:
        ours, theirs = map_now["fallen"][side], map_now["fallen"]["dire" if side == "radiant" else "radiant"]
        lines.append(
            f"ПОСТРОЙКИ (миникарта): у нас снесено: {', '.join(ours) or 'ничего'}. "
            f"У врагов снесено: {', '.join(theirs) or 'ничего'}."
        )
        if ALL_T4 in theirs:
            lines.append("ТРОН ВРАГОВ ОТКРЫТ: обе их T4 уже снесены, добивать перед троном нечего.")
        if ALL_T4 in ours:
            lines.append("НАШ ТРОН ОТКРЫТ: обе наши T4 снесены.")
        for lost, who in ((theirs, "У нас"), (ours, "У врагов")):
            if sum(x.startswith("казарма") for x in lost) == 6:
                lines.append(f"{who} мегакрипы.")
    state, _ = current()
    enemies = [u for u, team in (journal.get("heroes") or {}).items() if (team == 2) != (side == "radiant")]
    if state and enemies:
        names = {x["name"]: x["localized_name"] for x in dota.heroes().values()}
        seen, lost = [], []
        for unit in enemies:
            at, x, y = map_now["spotted"].get(unit, (None, 0, 0))
            ago = None if at is None else max(0, int(state["clock"] - at))
            if ago is None or ago > 90:
                lost.append(names.get(unit, unit))
            else:
                when = "сейчас" if ago < 3 else f"{ago} с назад"
                seen.append(f"{names.get(unit, unit)}: {area(x, y, side)}, {when}")
        lines.append(
            "ГДЕ ВРАГИ (миникарта): " + ("; ".join(seen) or "никого не видно")
            + (f". Давно не видно: {', '.join(lost)}" if lost else "") + "."
        )
        killed = map_now["kills"][-1][1] - map_now["kills"][0][1] if map_now["kills"] else 0
        if killed > 0:
            lines.append(
                f"СВЕЖИЕ УБИЙСТВА: за последние 100 с наши убили врагов: {killed}. Кто из них ещё мёртв, игра не говорит: "
                "позиция выше может быть позицией уже мёртвого, не пиши, что он там сейчас или идёт к нам. "
                "Если убито трое и больше, это окно на постройки или Рошана."
            )
    return "\n".join(lines)


def sides():
    """Who is whose in the current match, in words for the model."""
    side = journal.get("side")
    if not side or not active_match():
        return ""
    ours, theirs = ("Radiant", "Dire") if side == "radiant" else ("Dire", "Radiant")
    text = (
        f"СТОРОНА (из самой игры): ник игрока «{journal.get('nick', '')}», он играет за {ours}. "
        f"Все герои {ours} союзники, все герои {theirs} враги."
    )
    number = 2 if side == "radiant" else 3
    heroes = journal.get("heroes") or {}
    if heroes:
        names = {x["name"]: x["localized_name"] for x in dota.heroes().values()}
        allies, enemies = (
            ", ".join(names.get(u, u) for u, team in heroes.items() if (team == number) is own) or "пока не видно"
            for own in (True, False)
        )
        text += f"\nСОСТАВ (что показала миникарта): союзники: {allies}. Враги: {enemies}."
    return text


# The stages before the map: heroes are being picked, there is no hero panel and no scoreboard to read.
DRAFT = {"WAIT_FOR_PLAYERS_TO_LOAD", "CUSTOM_GAME_SETUP", "HERO_SELECTION", "PLAYER_DRAFT", "STRATEGY_TIME",
         "TEAM_SHOWCASE", "WAIT_FOR_MAP_TO_LOAD"}


# The stages of them where a hero can still be taken.
PICKING = {"CUSTOM_GAME_SETUP", "HERO_SELECTION", "PLAYER_DRAFT"}


def drafting():
    """Whether the game has just said that heroes are still being picked."""
    fresh = game and time.time() - game["received"] < 45
    return bool(fresh and str(game.get("phase", "")).removeprefix("DOTA_GAMERULES_STATE_") in DRAFT)


def choosing():
    """Whether a hero is still being chosen: the answer has seconds, not a minute."""
    return drafting() and str(game.get("phase", "")).removeprefix("DOTA_GAMERULES_STATE_") in PICKING


def out_of_match():
    """Whether the game has just said that no match is on the screen: the main menu (no stage at all), the draft, the
    screen after the game. A silent game says nothing either way: screenshots work without the connection too."""
    fresh = game and time.time() - game["received"] < 45
    phase = str(game.get("phase", "")).removeprefix("DOTA_GAMERULES_STATE_")
    return bool(fresh and phase not in ("PRE_GAME", "GAME_IN_PROGRESS"))


def current():
    """The match state and how many seconds ago the game last reported."""
    if not game:
        return None, None
    return game["state"], int(time.time() - game["received"])
