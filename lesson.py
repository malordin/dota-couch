"""What a review needs to teach, not only to retell fights: the lane, the draft, the map and each death."""

import collections
import json
import logging
import math
from pathlib import Path

import dota
import etalon
from replay import DATA, frame, open_timeline, opendota

LANE_END = 600
NEAR = 1800
RUNES = {0: "двойного урона", 1: "ускорения", 2: "иллюзий", 3: "невидимости", 4: "регенерации",
         5: "богатства", 6: "волшебства", 7: "воды", 8: "мудрости", 9: "щита"}
MARKS = {"item_bottle": "Bottle", "item_boots": "сапоги", "item_travel_boots": "Boots of Travel", "item_blink": "Blink Dagger"}

log = logging.getLogger("coach")


def clock(t):
    return f"{'-' if t < 0 else ''}{abs(int(t)) // 60}:{abs(int(t)) % 60:02d}"


def zone(x, y, radiant):
    """A rough place on the map, seen from the player's side."""
    base = (x < -4600 and y < -4200) or (x > 4400 and y > 3900)
    if base:
        return "своя база" if (x < 0) == radiant else "чужая база"
    if abs(x - y) < 1100:
        return "мид"
    if y > 4800 or x < -5400:
        return "верхняя линия"
    if y < -4800 or x > 5400:
        return "нижняя линия"
    if abs(x + y) < 1100:
        return "река"
    side = "свой лес" if (x + y < 0) == radiant else "чужой лес"
    return side + (" сверху" if y > x else " снизу")


def frames(path, idx, wanted):
    found = {}
    with open_timeline(path) as f:
        for line in f:
            if not line.startswith("T "):
                continue
            second = int(line.split(" ", 2)[1]) // 1000
            if second in wanted and second not in found:
                shot = frame(line.split(), idx)
                if shot:
                    found[second] = shot
    return found


def near(shot, idx):
    """Living heroes within reach of the player: (own, enemies)."""
    me = shot["units"][idx]
    close = [u for n, u in enumerate(shot["units"]) if n != idx and not u[6] and math.dist(u[1:3], me[1:3]) <= NEAR]
    return sum(u[3] == me[3] for u in close), sum(u[3] != me[3] for u in close)


def draft(report, match, idx):
    hero = report["players"][idx]["hero_id"]
    names = {p["hero_id"]: p["hero"] for p in report["players"]}
    enemies = {p["hero_id"] for p in report["players"] if not p["ally"]}
    out = {}
    try:
        rows = opendota(f"matchups-{hero}.json", f"heroes/{hero}/matchups", 3)
        out["винрейт_моего_героя_против"] = {
            names[r["hero_id"]]: f"{100 * r['wins'] / r['games_played']:.0f}% за {r['games_played']} игр"
            for r in rows if r["hero_id"] in enemies and r["games_played"]
        }
    except Exception:
        log.warning("No matchups for hero %s", hero, exc_info=True)
    picks = {p["hero_id"]: p["order"] for p in match.get("picks_bans") or [] if p.get("is_pick")}
    me = match["players"][idx]
    for n, mp in enumerate(match["players"]):
        foe = mp.get("hero_id")
        if foe in enemies and mp.get("lane") == me.get("lane") and foe in picks and hero in picks:
            out.setdefault("порядок_пика", []).append(
                f"{names[foe]} взяли {'раньше' if picks[foe] < picks[hero] else 'позже'} моего героя"
            )
    return out


def lane(report, match, idx):
    """The first ten minutes against whoever stood opposite."""
    me = match["players"][idx]
    mine = report["players"][idx]["ally"]
    foes = [n for n, p in enumerate(report["players"]) if p["ally"] != mine and match["players"][n].get("lane") == me.get("lane")]
    if not me.get("lh_t") or not me.get("lane"):
        return {}
    rows = []
    for minute in (2, 4, 6, 8, 10):
        parts = []
        for n in [idx, *foes]:
            p = match["players"][n]
            if minute < len(p.get("lh_t") or []):
                who = "я" if n == idx else report["players"][n]["hero"]
                parts.append(f"{who}: ластхиты {p['lh_t'][minute]}, денаи {p['dn_t'][minute]}, "
                             f"золото {p['gold_t'][minute]}, опыт {p['xp_t'][minute]}")
        rows.append(f"{minute}:00. " + "; ".join(parts))
    detail = {}
    for n in [idx, *foes]:
        p = match["players"][n]
        first = {}
        for e in p.get("purchase_log") or []:
            name = "item_" + str(e.get("key", ""))
            if name in MARKS:
                first.setdefault(MARKS[name], clock(e["time"]))
        detail["я" if n == idx else report["players"][n]["hero"]] = dict(
            куплено=first,
            руны_до_20=[f"{clock(e['time'])} {RUNES.get(int(e['key']), e['key'])}" for e in p.get("runes_log") or [] if e["time"] <= 2 * LANE_END],
            смерти_до_10=[f"{clock(t)} добил {killer}" for t, killer in report["players"][n].get("dead") or [] if t <= LANE_END],
        )
    return dict(по_минутам=rows, подробности=detail, эффективность_моей_линии_процентов=me.get("lane_efficiency_pct"))


def deaths(report, match, idx, seen, radiant):
    me = report["players"][idx]
    buybacks = [e["time"] for e in match["players"][idx].get("buyback_log") or []]
    slots = {p["hero"]: n for n, p in enumerate(report["players"])}
    out, last = [], None
    for t, killer in me.get("dead") or []:
        parts = [f"{clock(t)} добил {killer}"]
        before = seen.get(t - 6) or seen.get(t - 5)
        at = seen.get(t - 1)
        if at:
            unit = at["units"][idx]
            own, enemy = near(at, idx)
            parts.append(f"где: {zone(unit[1], unit[2], radiant)}; своих рядом {own}, врагов {enemy}")
        if before:
            parts.append(f"HP за 6 с до смерти {before['hp']}")
            n = slots.get(killer)
            if n is not None:
                foe = before["units"][n]
                # A frame holds who sees each hero: index 4 is radiant's sight, 5 is dire's.
                parts.append(f"{killer} за 6 с до смерти {'был виден' if foe[4 if radiant else 5] else 'не был виден'}")
        if last is not None and t - last < 120:
            parts.append(f"через {t - last} с после прошлой смерти")
        if any((last or 0) < b < t and t - b <= 60 for b in buybacks):
            parts.append("сразу после выкупа")
        if last is not None:
            back = next((s for s in sorted(seen) if last < s < t and not seen[s]["units"][idx][6]), None)
            if back is not None and t - back <= 30:
                parts.append(f"через {t - back} с после возрождения")
        out.append("; ".join(parts))
        last = t
    return out


def roaming(report, match, idx, seen, radiant):
    """Where the player was and what it brought, two minutes a line, after the lane."""
    me = match["players"][idx]
    lh, lead = me.get("lh_t") or [], report.get("lead") or []
    my_tag = "goodguys" if radiant else "badguys"
    out = []
    for start in range(LANE_END, int(report["duration"]) - 30, 120):
        end = min(start + 120, int(report["duration"]))
        places = collections.Counter()
        for t in range(start, end, 10):
            shot = seen.get(t)
            if shot and "dead" not in shot["flags"]:
                unit = shot["units"][idx]
                places[zone(unit[1], unit[2], radiant)] += 1
        total = sum(places.values())
        where = ", ".join(f"{name} {round(100 * n / total)}%" for name, n in places.most_common(2)) if total else "мёртв"
        a, b = start // 60, min(end // 60, len(lh) - 1)
        gained = lh[b] - lh[a] if lh and b > a else 0
        fell = [
            ("мы потеряли " if my_tag in str(e.get("key")) else "враги потеряли ") + str(e.get("key")).split("guys_")[-1]
            for e in match.get("objectives") or []
            if e.get("type") == "building_kill" and start <= e.get("time", -1) < end
        ]
        line = f"{clock(start)}-{clock(end)}: {where}; ластхитов +{gained}; смертей {sum(start <= t < end for t, _ in report['players'][idx].get('dead') or [])}"
        if lead:
            line += f"; перевес по золоту {lead[min(len(lead) - 1, end // 60)]}"
        if fell:
            line += "; " + ", ".join(fell)
        out.append(line)
    return out


def chances(report, match, idx, seen, radiant):
    """Moments when the enemy was down several heroes, and where the player went instead of taking something."""
    side = 2 if radiant else 3
    out, last = [], -60
    for t in sorted(seen):
        shot = seen[t]
        dead = [u for u in shot["units"] if u[6]]
        foes = sum(u[3] != side for u in dead)
        if t < LANE_END or t - last < 60 or foes < 3 or foes - (len(dead) - foes) < 2:
            continue
        last = t
        # Kills land one after another: take the best moment of the next twenty seconds.
        foes, dead = max(
            ((sum(u[3] != side for u in seen[s]["units"] if u[6]), [u for u in seen[s]["units"] if u[6]])
             for s in seen if t <= s <= t + 20), key=lambda x: x[0]
        )
        places = []
        for s in (t, t + 20, t + 40):
            later = seen.get(s)
            if later:
                unit = later["units"][idx]
                places.append("мёртв" if unit[6] else zone(unit[1], unit[2], radiant))
        lead = report.get("lead") or []
        enemy_tag = "badguys" if radiant else "goodguys"
        taken = [str(e.get("key")).split("guys_")[-1] for e in match.get("objectives") or []
                 if e.get("type") == "building_kill" and enemy_tag in str(e.get("key")) and t <= e.get("time", -1) <= t + 60]
        out.append(f"{clock(t)}: мертвы {foes} врагов и {len(dead) - foes} своих"
                   + (f", перевес по золоту после этого {lead[min(len(lead) - 1, t // 60 + 1)]}" if lead else "")
                   + f"; я тогда и через 20 и 40 с: {', '.join(places)}; за минуту взяли: {', '.join(taken) or 'ничего'}")
    return out


def hurt(idx, seen):
    """Long walks on low health: the portal or the fountain was the right call."""
    out, start, high = [], None, collections.deque()
    for t in sorted(seen):
        shot = seen[t]
        alive = not shot["units"][idx][6]
        high.append((t, shot["hp"]))
        while high[0][0] < t - 180:
            high.popleft()
        low = alive and shot["hp"] < 0.4 * max(hp for _, hp in high)
        if low and start is None:
            ready = any(state[0] == "possible" for name, state in shot["buttons"].items() if "Teleport" in name or "Travel" in name)
            start = (t, shot["hp"], ready)
        elif not low and start is not None:
            if t - start[0] >= 40:
                out.append(f"{clock(start[0])}-{clock(t)} с малым HP ({start[1]} в начале), "
                           f"телепорт в начале {'был готов' if start[2] else 'не был готов'}")
            start = None
    return out


def popular(hero):
    """What this hero is usually bought, by phase of the game."""
    shop = {v.get("id"): v.get("dname") or k for k, v in dota.items().items()}
    phases = opendota(f"popularity-{hero}.json", f"heroes/{hero}/itemPopularity", 30)
    return {
        phase.removesuffix("_game_items"): [shop.get(int(i), i) for i, _ in sorted(rows.items(), key=lambda x: -x[1])[:8]]
        for phase, rows in phases.items()
    }


def skills(mm):
    """Which ability each of the first skill points went to: a missing stun shows nowhere else."""
    names = opendota("ability-ids.json", "constants/ability_ids", 30)
    return [
        f"{n} очко: {dota.ability_name(names.get(str(ident), str(ident)))}"
        for n, ident in enumerate((mm.get("ability_upgrades_arr") or [])[:9], 1)
    ]


POSITIONS = {"mid": "мид", "core": "кор на боковой линии", "support": "саппорт"}


def references():
    """What etalon.py built out of public and professional matches."""
    return json.loads(Path(__file__).with_name("etalon.json").read_text())


def compare(match, idx, data):
    """The player's numbers next to what the same hero does on the same position."""
    players = [dict(radiant=n < 5, gold=p.get("gold_t") or [0], role=p.get("lane_role")) for n, p in enumerate(match["players"])]
    pos = etalon.position(dict(players=players), players[idx])
    me = match["players"][idx]
    key = f"{me['hero_id']}:{pos}"
    pro, pub = data["pro"]["heroes"].get(key), data["heroes"].get(key) or {}
    everyone = data["pro"]["positions"].get(pos) or {}
    names = dict(lh="ластхиты", dn="денаи", gold="золото", xp="опыт")
    rows = []
    for minute in etalon.MINUTES:
        t = str(minute)
        for metric, name in names.items():
            series = me.get(metric + "_t") or []
            if minute >= len(series):
                continue
            found = [f"я {series[minute]}"]
            if pro and metric in pro.get(t, {}):
                found.append(f"про на этом герое {pro[t][metric]} ({pro['n']} игр)")
            if metric in everyone.get(t, {}):
                found.append(f"про на этой позиции {everyone[t][metric]}")
            if metric in pub.get(t, {}):
                found.append(f"лучшая четверть обычных игроков на этом герое от {pub[t][metric][1]} ({pub[t]['n']} игр)")
            rows.append(f"{minute}:00 {name}: " + ", ".join(found))
    bought = {}
    for e in me.get("purchase_log") or []:
        bought.setdefault(e["key"], e["time"])
    items = [
        f"{dota.items().get(item, {}).get('dname') or item}: про берут к {clock(second)} ({games} игр), "
        + (f"я взял в {clock(bought[item])}" if item in bought else "я не брал")
        for item, (second, games) in sorted(data["pro"]["items"].get(str(me["hero_id"]), {}).items(), key=lambda x: x[1][0])
    ]
    return dict(позиция=POSITIONS[pos], цифры=rows, предметы_на_этом_герое_у_про=items)


def odds(report, match, idx, data):
    """The chance to win minute by minute by the lead, the towers and the Aegis, from the player's side."""
    slim = dict(
        gold=match.get("radiant_gold_adv") or [], xp=match.get("radiant_xp_adv") or [],
        buildings=[[e["time"], e["key"]] for e in match.get("objectives") or [] if e.get("type") == "building_kill"],
        aegis=[[e["time"], e.get("slot", 0) < 5] for e in match.get("objectives") or [] if e.get("type") == "CHAT_MESSAGE_AEGIS"],
    )
    radiant = idx < 5
    series = []
    for minute in range(min(len(slim["gold"]), len(slim["xp"]))):
        p = etalon.chance(data["weights"], etalon.features(slim, minute))
        series.append(round(100 * (p if radiant else 1 - p)))
    died = [t for t, _ in report["players"][idx].get("dead") or []]
    drops = sorted(range(5, len(series) - 1), key=lambda m: series[m + 1] - series[m])[:5]
    ours, theirs = ("goodguys", "badguys") if radiant else ("badguys", "goodguys")

    def fell(m):
        found = [("мы потеряли " if ours in k else "враги потеряли ") + k.split("guys_")[-1]
                 for t, k in slim["buildings"] if m * 60 <= t < m * 60 + 60 and (ours in k or theirs in k)]
        return ", " + ", ".join(found) if found else ""
    return dict(
        по_минутам_процентов={f"{m}:00": series[m] for m in range(5, len(series), 5)},
        где_упал_сильнее_всего=[
            f"{m}:00-{m + 1}:00: с {series[m]}% до {series[m + 1]}%" + fell(m)
            + (", мои смерти: " + ", ".join(clock(t) for t in died if m * 60 <= t < m * 60 + 60)
               if any(m * 60 <= t < m * 60 + 60 for t in died) else ", я не умирал")
            for m in sorted(drops) if series[m + 1] - series[m] <= -5
        ],
        на_скольких_матчах_обучено=data["matches"],
    )


def facts(key, report, match):
    idx = report["player"]
    me, mm = report["players"][idx], match["players"][idx]
    radiant = idx < 5
    out = dict(пики=draft(report, match, idx), линия=lane(report, match, idx))
    out["сравнение_с_игроками_на_этом_герое"] = {
        name: f"{v['raw']:.2f}, это лучше чем у {100 * v['pct']:.0f}% игроков"
        for name, v in (mm.get("benchmarks") or {}).items()
        if name in ("gold_per_min", "xp_per_min", "last_hits_per_min", "deaths_per_min", "hero_damage_per_min", "tower_damage")
    }
    # The match gives ward places on a 64..192 grid, the replay in world units.
    out["мои_варды"] = {
        kind: [f"{clock(e['time'])} {zone((e['x'] - 128) * 128, (e['y'] - 128) * 128, radiant)}" for e in mm.get(log_name) or []]
        for kind, log_name in (("обсерверы", "obs_log"), ("сентри", "sen_log"))
    }
    out["мои_покупки"] = [f"{clock(e['time'])} {e['key']}" for e in mm.get("purchase_log") or []]
    out["мои_выкупы"] = [clock(e["time"]) for e in mm.get("buyback_log") or []]
    try:
        out["моя_прокачка"] = skills(mm)
        out["что_обычно_берут_на_этом_герое"] = popular(me["hero_id"])
    except Exception:
        log.warning("No reference data for hero %s", me.get("hero_id"), exc_info=True)
    try:
        data = references()
        out["эталон"] = compare(match, idx, data)
        out["шанс_победы"] = odds(report, match, idx, data)
    except Exception:
        log.warning("No reference numbers for %s", key, exc_info=True)
    path = DATA / (key + ".txt")
    if path.exists():
        wanted = {t - back for t, _ in me.get("dead") or [] for back in (1, 5, 6)}
        wanted |= set(range(0, int(report["duration"]), 2))
        seen = frames(path, idx, wanted)
        out["мои_смерти"] = deaths(report, match, idx, seen, radiant)
        out["где_я_был_после_линии"] = roaming(report, match, idx, seen, radiant)
        out["шансы_когда_враги_мертвы"] = chances(report, match, idx, seen, radiant)
        out["долго_с_малым_HP"] = hurt(idx, seen)
    return out
