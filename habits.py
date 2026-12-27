"""What goes wrong again and again, counted from the player's own replays. No model: only what the replay shows."""

import json, logging, math, threading, time

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

import coach
import dota
from replay import DATA, HARD, frame, open_timeline, store

# Buttons that keep a hero alive: replay class name -> (item name in the live game, name to show).
SAVES = {
    "Black_King_Bar": ("item_black_king_bar", "Black King Bar"),
    "BlinkDagger": ("item_blink", "Blink Dagger"),
    "GhostScepter": ("item_ghost", "Ghost Scepter"),
    "ForceStaff": ("item_force_staff", "Force Staff"),
    "Hurricane_Pike": ("item_hurricane_pike", "Hurricane Pike"),
    "Glimmer_Cape": ("item_glimmer_cape", "Glimmer Cape"),
    "Lotus_Orb": ("item_lotus_orb", "Lotus Orb"),
    "MantaStyle": ("item_manta", "Manta Style"),
    "Cyclone": ("item_cyclone", "Eul's Scepter of Divinity"),
    "Satanic": ("item_satanic", "Satanic"),
}
ITEM_NAMES = {item: name for item, name in SAVES.values()}
NEAR = 1600  # world units: who counts as taking part in a death
GAMES = 10
FILE = DATA / "habits.json"


def deaths(key):
    """How each death of the player went: who was around and what was left unpressed."""
    report = json.loads((DATA / (key + ".report")).read_text())
    idx = report["player"]
    times = [int(t) for t, _ in report["players"][idx]["dead"]]
    wanted = {t - n for t in times for n in range(7)}
    seen = {}
    with open_timeline(DATA / (key + ".txt")) as f:
        for line in f:
            if not line.startswith("T "):
                continue
            second = int(line.split(" ", 2)[1]) // 1000
            if second not in wanted or second in seen:
                continue
            a = line.split()
            shot = frame(a, idx)
            if shot:
                # The ultimate sits in the sixth ability slot.
                shot["ult"] = next((x.split(",")[1] for x in a[16:] if x.startswith("5,")), None)
                seen[second] = shot
    out, last = [], -1000
    for t in times:
        before = [seen[s] for s in range(t - 6, t) if s in seen]
        if not before:
            continue
        around = before[max(0, len(before) - 3)]
        me = around["units"][idx]
        near = [u for n, u in enumerate(around["units"]) if n != idx and not u[6] and math.dist(u[1:3], me[1:3]) < NEAR]
        ult = next((x["ult"] for x in reversed(before) if x["ult"]), None)
        has, ready = [], []
        for name in [*SAVES, *([ult] if ult and dota.is_ultimate(ult) else [])]:
            states = [x["buttons"][name][0] for x in before if name in x["buttons"]]
            if not states:
                continue
            has.append(name)
            # Two seconds in which it could be pressed, and it didn't go on cooldown afterwards.
            if states.count("possible") >= 2 and "cd" not in states[states.index("possible"):]:
                ready.append(name)
        out.append(
            dict(
                t=t,
                allies=sum(u[3] == me[3] for u in near),
                enemies=sum(u[3] != me[3] for u in near),
                has=has,
                ready=ready,
                stunned=sum(bool(set(x["flags"]) & HARD) for x in before),
                again=t - last <= 120,
            )
        )
        last = t
    return out


def facts_of(key):
    """Stored deaths of one match; None while the match can't be read yet."""
    path = DATA / (key + ".deaths")
    if path.exists():
        return json.loads(path.read_text())
    report = DATA / (key + ".report")
    if not ((DATA / (key + ".txt")).exists() and report.exists() and json.loads(report.read_text())["parsed"]):
        return None
    found = deaths(key)
    store(path, found)
    return found


def shown(name):
    return SAVES[name][1] if name in SAVES else dota.ability_name(dota.ability_key(name))


def count(matches):
    """Habits out of {match key: deaths}: something that happened in several games, not once."""
    rows = [(key, d) for key, found in matches.items() for d in found]
    out = []

    def habit(ident, found, base, share, title, stat, remind):
        if len(found) >= 3 and len({k for k, _ in found}) >= 3 and len(found) >= share * len(base):
            out.append(
                dict(id=ident, title=title, remind=remind, count=len(found),
                     stat=stat.format(n=len(found), of=len(base), games=len({k for k, _ in found})))
            )

    habit(
        "outnumbered",
        # Alone against two or more, or two bodies short with friends around.
        [r for r in rows if r[1]["enemies"] >= 2 and (not r[1]["allies"] or r[1]["enemies"] - r[1]["allies"] >= 3)],
        rows, 0.25,
        "Ловят в меньшинстве",
        "{n} из {of} смертей: один против двоих и больше или вас на двое меньше",
        "Не заходи туда, где врагов может быть несколько, а своих рядом нет.",
    )
    habit(
        "again",
        [r for r in rows if r[1]["again"]], rows, 0.2,
        "Умираешь второй раз подряд",
        "{n} из {of} смертей меньше чем через две минуты после прошлой",
        "После смерти не возвращайся туда же: смени зону или иди к своим.",
    )
    ults = {name for _, d in rows for name in d["has"] if name not in SAVES}
    habit(
        "ult",
        [r for r in rows if set(r[1]["ready"]) & ults], [r for r in rows if set(r[1]["has"]) & ults], 0.25,
        "Умираешь с готовым ультом",
        "{n} из {of} смертей ульт был готов и не нажат, каток с этим: {games}",
        "Враг уже на тебе: сначала ульт, потом всё остальное.",
    )
    for name, (_, label) in SAVES.items():
        habit(
            "save:" + name,
            [r for r in rows if name in r[1]["ready"]], [r for r in rows if name in r[1]["has"]], 0.3,
            "Умираешь с готовым " + label,
            "{n} из {of} смертей с " + label + " он был готов и не нажат",
            label + " жми до того, как на тебе повиснет стан.",
        )
    return sorted(out, key=lambda h: -h["count"])[:4]


def latest():
    """The player's own newest matches: the feed marks them, imports of other heroes stay out."""
    found = []
    for item in list(coach.pending.values()):
        key = str(item.get("done", ""))
        report = DATA / (key + ".report")
        if "-" in key and report.exists():
            found.append((json.loads(report.read_text())["start"], key))
    return [key for _, key in sorted(found, reverse=True)]


def update():
    matches = {}
    for key in latest():
        found = facts_of(key)
        if found is not None:
            matches[key] = found
        if len(matches) == GAMES:
            break
    found = dict(games=len(matches), list=count(matches))
    if found != current():  # every write throws away the cached mistakes of all matches
        store(FILE, found)


def current():
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return dict(games=0, list=[])


def story():
    """The habits in words, for the coach."""
    told = current()
    if not told["list"]:
        return ""
    lines = [f"- {h['title']}: {h['stat']}." for h in told["list"]]
    return f"ПРИВЫЧКИ ИГРОКА (посчитаны по повторам, последние каток: {told['games']}):\n" + "\n".join(lines)


def about(key):
    """The deaths of one match in words, for the review."""
    lines = []
    for d in facts_of(key) or []:
        ready = ", ".join(map(shown, d["ready"]))
        lines.append(
            f"{d['t'] // 60}:{d['t'] % 60:02d} рядом своих {d['allies']}, врагов {d['enemies']}; "
            f"в стане {d['stunned']} с из последних 6"
            + (f"; готово и не нажато: {ready}" if ready else "")
        )
    return "Смерти по повтору:\n" + "\n".join(lines) if lines else ""


def keep_up():
    while True:
        try:
            update()
        except Exception as e:
            logging.getLogger("coach").warning("Habits failed", exc_info=True)
        time.sleep(120)


def alone(key):
    """Per-slot death times where no living teammate was within 1200 and >= 2 living enemies within 1800."""
    txt = DATA / (key + ".txt")
    if not txt.exists():
        return None
    report = json.loads((DATA / (key + ".report")).read_text())
    idx = report["player"]
    players = report.get("players") or []
    by_slot = {s: [int(t) for t, _ in players[s].get("dead") or []] for s in range(min(10, len(players)))}
    wanted = {t - n for ts in by_slot.values() for t in ts for n in range(9)}
    seen = {}
    if wanted:
        with open_timeline(txt) as f:
            for line in f:
                if not line.startswith("T "):
                    continue
                second = int(line.split(" ", 2)[1]) // 1000
                if second not in wanted or second in seen:
                    continue
                shot = frame(line.split(), idx)
                if shot:
                    seen[second] = shot["units"]
    out = {}
    for slot in range(10):
        found = []
        for t in by_slot.get(slot, []):
            # Prefer 3 s before death, then nearest earlier second in t-8..t where this hero is alive.
            units = None
            for s in (*range(t - 3, t - 9, -1), t - 2, t - 1, t):
                u = seen.get(s)
                if u and len(u) > slot and not u[slot][6]:
                    units = u
                    break
            if not units:
                continue
            me = units[slot]
            my_half = slot < 5
            allies = sum(
                1
                for n in range(10)
                if n != slot and (n < 5) == my_half and not units[n][6] and math.dist(units[n][1:3], me[1:3]) <= 1200
            )
            enemies = sum(
                1
                for n in range(10)
                if (n < 5) != my_half and not units[n][6] and math.dist(units[n][1:3], me[1:3]) <= 1800
            )
            if allies == 0 and enemies >= 2:
                found.append(t)
        out[str(slot)] = sorted(found)
    return out


def alone_of(key):
    """Cached solo outnumbered deaths per player slot, or None when no replay file exists."""
    path = DATA / (key + ".alone")
    report = DATA / (key + ".report")
    if not ((DATA / (key + ".txt")).exists() and report.exists()):
        return None
    # Parsing by OpenDota rewrites the report and brings the deaths: an older cache is then worthless.
    if path.exists() and path.stat().st_mtime >= report.stat().st_mtime:
        return json.loads(path.read_text())
    found = alone(key)
    if found is not None:
        store(path, found)
    return found


async def alone_deaths(req):
    """Per-hero solo outnumbered death times, or null when no replay file exists."""
    key = req.query_params.get("key", "")
    if not key.replace("-", "").isdigit() or not (DATA / (key + ".report")).exists():
        return JSONResponse({"error": "Сначала импортируй матч"}, 400)
    return JSONResponse(await run_in_threadpool(alone_of, key), headers={"Cache-Control": "no-store"})


async def fight_deaths(req):
    """Deaths of one match for the replay screen, with names ready to show."""
    key = req.query_params.get("key", "")
    if not key.replace("-", "").isdigit() or not (DATA / (key + ".report")).exists():
        return JSONResponse({"error": "Сначала импортируй матч"}, 400)

    def read():
        return [
            {**d, "ready": [shown(x) for x in d["ready"]]}
            for d in facts_of(key) or []
        ]

    return JSONResponse(await run_in_threadpool(read))


# Intermediate slots that are real power spikes on their own even when upgraded later.
KEY_SLOTS = frozenset({
    "diffusal_blade",
    "maelstrom",
    "invis_sword",
    "blink",
    "sange",
    "yasha",
    "kaya",
    "lesser_crit",
    "orchid",
    "force_staff",
    "dragon_lance",
    "echo_sabre",
    "cyclone",
    "rod_of_atos",
    "basher",
    "ghost",
    "aether_lens",
    "mekansm",
    "arcane_boots",
    "vanguard",
    "phylactery",
})


def match_data(key):
    """What the report leaves out, per player: gold by minute, item timings, final build, gold sources."""
    try:
        match = json.loads((DATA / (key.split("-")[0] + ".json")).read_text())
    except (OSError, ValueError):
        return {"available": False}
    shop = dota.items()
    by_id = {v["id"]: k for k, v in shop.items() if v.get("id")}

    def named(item):
        return {"key": item, "name": shop.get(item, {}).get("dname") or item}

    players = []
    for p in match.get("players") or []:
        gold = p.get("gold_reasons") or {}
        bought = {}
        for entry in p.get("purchase_log") or []:
            item = entry.get("key") or ""
            info = shop.get(item) or {}
            cost = info.get("cost") or 0
            # Only real slots: assembled items and a few buys that change how a fight goes.
            if cost < 1400 or not (info.get("created") or item in ("blink", "aghanims_shard", "ghost")):
                continue
            bought.setdefault(item, {**named(item), "cost": cost, "time": int(entry.get("time") or 0)})
        # Drop intermediate parts unless the player actually played with a key power-spike slot before upgrading.
        bought_times = {item: entry["time"] for item, entry in bought.items()}
        for item in list(bought):
            for part in shop.get(item, {}).get("components") or []:
                if part in bought and not (part in KEY_SLOTS and bought_times[item] - bought[part]["time"] >= 60):
                    bought.pop(part, None)
        players.append(
            {
                "networth_t": p.get("gold_t") or [],
                "lane_role": p.get("lane_role") or 0,
                "dead_s": int(p.get("life_state_dead") or 0),
                "gold_reasons": {
                    "creeps": gold.get("13", 0),
                    "neutrals": gold.get("14", 0),
                    "heroes": gold.get("12", 0),
                    "buildings": gold.get("11", 0),
                    "death_loss": -min(0, gold.get("1", 0)),
                },
                "items": [named(by_id[p[f"item_{n}"]]) for n in range(6) if p.get(f"item_{n}") in by_id],
                "shard": bool(p.get("aghanims_shard")),
                "scepter": bool(p.get("aghanims_scepter")),
                "timings": sorted(bought.values(), key=lambda x: x["time"]),
            }
        )
    return {"available": True, "players": players}


async def match_details(req):
    key = req.query_params.get("key", "")
    if not key.replace("-", "").isdigit() or not (DATA / (key + ".report")).exists():
        return JSONResponse({"error": "Сначала импортируй матч"}, 400)
    return JSONResponse(await run_in_threadpool(match_data, key))


def install(app):
    app.router.routes.insert(0, Route("/alone", alone_deaths))
    app.router.routes.insert(0, Route("/deaths", fight_deaths))
    app.router.routes.insert(0, Route("/api/details", match_details))
    threading.Thread(target=keep_up, daemon=True).start()
