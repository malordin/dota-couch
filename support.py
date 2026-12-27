"""What a support is judged by besides kills and deaths: the ultimate, wards over time, saves. Counted from the
replay, no model calls. The same lines go to the page and to the coach."""

import collections, math

import mistakes_detectors as det
from replay import HARD, norm, open_timeline

# Buttons that keep an ally alive. ponytail: a hand-kept list, a save missing from it is not counted.
SAVES = {
    "glimmercape": "Glimmer Cape", "forcestaff": "Force Staff", "hurricanepike": "Hurricane Pike",
    "lotusorb": "Lotus Orb", "cyclone": "Eul's Scepter", "windwaker": "Wind Waker", "solarcrest": "Solar Crest",
    "winterwyverncoldembrace": "Cold Embrace", "dazzleshallowgrave": "Shallow Grave",
    "oraclefalsepromise": "False Promise", "abaddonaphoticshield": "Aphotic Shield",
    "omniknightpurification": "Purification", "omniknightguardianangel": "Guardian Angel",
    "shadowdemondisruption": "Disruption", "vengefulspiritnetherswap": "Nether Swap",
    "obsidiandestroyerastralimprisonment": "Astral Imprisonment", "treantlivingarmor": "Living Armor",
    "undyingsoulrip": "Soul Rip", "wisptether": "Tether", "lichfrostshield": "Frost Shield",
    "warlockshadowword": "Shadow Word", "huskarinnervitality": "Inner Vitality",
}
CLOSE = 900  # world units: near enough to have pressed something on the ally
NO_WARDS = 360  # seconds without an observer of one's own worth pointing at


def _tm(t):
    return f"{t // 60}:{t % 60:02d}"


def _team(idx):
    return range(0, 5) if idx < 5 else range(5, 10)


def wanted(players, idx, teamfights):
    """The seconds of the replay these facts need."""
    seconds = set()
    for fight in teamfights:
        seconds.update(range(int(fight["start"]), int(fight["end"]) + 1, 2))
    for slot in _team(idx):
        if slot != idx:
            for t, _ in players[slot].get("dead") or []:
                seconds.update((int(t) - 3, int(t) - 2, int(t) - 1))
    return {s for s in seconds if s >= 0}


def _uses(txt_path, unit):
    """(second, button, target) for everything the player pressed, from the combat log."""
    with open_timeline(txt_path) as f:
        for line in f:
            if line.startswith("E ") and unit in line:
                a = line.split()
                if len(a) > 5 and a[2] in ("ABILITY", "ITEM") and a[3] == unit:
                    yield int(a[1]) // 1000, norm(a[5]), a[4]


def _ult(ctx, uses, enemies):
    name = next((f["ult"] for _, f in sorted(ctx.seen.items()) if f.get("ult")), None)
    if not name or not det._is_active_ult(name, ctx.spells):
        return []
    casts = [t for t, button, _ in uses if button == norm(name)]
    shown = det._ult_display(name, ctx.spells)
    lines = [f"{shown} нажат раз: {len(casts)}" + (": " + ", ".join(map(_tm, casts)) if casts else "")]
    if len(casts) > 1:
        a, b = max(zip(casts, casts[1:]), key=lambda pair: pair[1] - pair[0])
        lines.append(f"Самый долгий перерыв: {(b - a) // 60} мин, с {_tm(a)} до {_tm(b)}")
    unused = []
    for fight in ctx.teamfights:
        start, end = int(fight["start"]), int(fight["end"])
        near = []
        for second in range(start, end + 1, 2):
            f = ctx.seen.get(second)
            if not f:
                continue
            me = f["units"][ctx.idx]
            if not me[6] and any(not f["units"][i][6] and math.dist(me[1:3], f["units"][i][1:3]) < det.NEAR for i in enemies):
                near.append(f)
        # Two looks with the button ready: one could be the instant before a stun.
        ready = sum(f["buttons"].get(name, [None])[0] == "possible" for f in near)
        if ready >= 2 and not any(start - 3 <= t <= end + 1 for t in casts):
            unused.append(start)
    if unused:
        lines.append("Был в драке с готовым ультом и не нажал: " + ", ".join(map(_tm, unused)))
    return lines


def _saves(ctx, uses):
    players, idx = ctx.players, ctx.idx
    me_unit = players[idx].get("unit")
    allies = {players[s].get("unit"): players[s]["hero"] for s in _team(idx) if s != idx}
    given = collections.defaultdict(collections.Counter)
    for _, button, target in uses:
        if button in SAVES and target in allies and target != me_unit:
            given[SAVES[button]][allies[target]] += 1
    lines = [
        f"{save} на союзников: {sum(on.values())} ({', '.join(f'{hero} {n}' for hero, n in on.most_common())})"
        for save, on in sorted(given.items(), key=lambda kv: -sum(kv[1].values()))
    ]
    missed = []
    for slot in _team(idx):
        if slot == idx:
            continue
        for t, _ in players[slot].get("dead") or []:
            t = int(t)
            f = next((ctx.seen[s] for s in (t - 2, t - 1, t - 3) if s in ctx.seen), None)
            if not f:
                continue
            me, ally = f["units"][idx], f["units"][slot]
            if me[6] or ally[6] or set(f["flags"]) & HARD or math.dist(me[1:3], ally[1:3]) > CLOSE:
                continue
            had = [SAVES[norm(b)] for b, v in f["buttons"].items() if v[0] == "possible" and norm(b) in SAVES]
            pressed = any(t - 4 <= at <= t and button in SAVES and target == players[slot].get("unit") for at, button, target in uses)
            if had and not pressed:
                missed.append((t, players[slot]["hero"], had))
    lines += [f"{_tm(t)} {hero} умер рядом, а готово было: {', '.join(had)}" for t, hero, had in sorted(missed)[:6]]
    if not missed:
        lines.append("Смертей союзников рядом с тобой при готовом сейве не было")
    return lines


def _wards(ctx):
    seen_at = lambda key: sorted(int(e["time"]) for e in ctx.me_m.get(key) or [])
    observers, sentries = seen_at("obs_log"), seen_at("sen_log")
    points = [0, *(t for t in observers if 0 < t < ctx.duration), ctx.duration]
    gaps = [[a, b] for a, b in zip(points, points[1:]) if b - a >= NO_WARDS]
    lines = [f"Обсерверов поставил: {len(observers)}" + (": " + ", ".join(_tm(max(0, t)) for t in observers) if observers else "")]
    if gaps:
        lines.append("Без твоих обсерверов: " + ", ".join(f"{_tm(a)}-{_tm(b)} ({(b - a) // 60} мин)" for a, b in gaps))
    lines.append(
        f"Сентри поставил: {len(sentries)}. Снял у врага обсерверов: {ctx.me_m.get('observer_kills') or 0}, "
        f"сентри: {ctx.me_m.get('sentry_kills') or 0}"
    )
    return lines, observers, gaps


def _other(ctx):
    smokes = sum(e.get("key") == "smoke_of_deceit" for e in ctx.me_m.get("purchase_log") or [])
    lines = [f"Стаков лагерей: {ctx.me_m.get('camps_stacked') or 0}. Смоков купил: {smokes}"]
    first = []
    for fight in ctx.teamfights:
        start, end = int(fight["start"]), int(fight["end"])
        fallen = sorted(
            (int(t), slot) for slot in _team(ctx.idx) for t, _ in ctx.players[slot].get("dead") or [] if start <= t <= end
        )
        if fallen and fallen[0][1] == ctx.idx:
            first.append(fallen[0][0])
    if first:
        lines.append("Умирал в драке первым из своих: " + ", ".join(map(_tm, first)))
    healed = ctx.me_m.get("hero_healing") or 0
    if healed:
        lines.append(f"Вылечил союзников: {healed}")
    return lines


def facts(ctx, txt_path):
    unit = ctx.players[ctx.idx].get("unit")
    uses = list(_uses(txt_path, unit)) if unit else []
    wards, observers, gaps = _wards(ctx)
    enemies = [i for i in range(10) if i not in _team(ctx.idx)]
    return {
        "lines": {"Ульт": _ult(ctx, uses, enemies), "Варды": wards, "Сейвы": _saves(ctx, uses), "Ещё": _other(ctx)},
        "observers": observers, "gaps": gaps, "duration": ctx.duration,
    }
