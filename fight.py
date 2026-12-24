"""One fight written out second by second, for the coach to review. No model here: only what the replay shows."""

import json, math
from functools import cache

import dota
import habits
from replay import DATA, window

# Presses that say nothing about a fight.
NOISE = ("item_ward_", "item_madstone", "item_tango", "item_branches")
CONTROL = {
    "stun": "стан", "hex": "хекс", "silence": "сайленс", "root": "рут", "mute": "мут",
    "taunt": "таунт", "nightmare": "сон",
}
STEP = 3  # seconds between position snapshots

TASK = (
    "Разбери только эту драку по выписке ниже, инструменты повтора не нужны. Ответь тремя блоками, "
    "каждый с новой строки, всего до 120 слов: «ЧТО ПРОИЗОШЛО:» одна-две фразы, как шла драка и где в ней был я; "
    "«ТВОЯ ОШИБКА:» одна главная, со временем; если я всё сделал правильно или умереть было не избежать, так и напиши, "
    "не выдумывай; «В СЛЕДУЮЩИЙ РАЗ:» одно конкретное действие для такой ситуации. Если в драку не стоило идти вообще, "
    "скажи это. Героев называй по именам, а не «коры» или «сапорты». Врагов с пометкой«не виден» моя команда в тот момент не видела. Расстояния в игровых единицах: "
    "обычный обзор около 1800, Blink Dagger прыгает на 1200."
)


def clock(t):
    return f"{int(t) // 60}:{int(t) % 60:02d}"


@cache
def button(name):
    """A button of the player, under the class name the replay uses."""
    return habits.shown(name)


@cache
def pressed(name):
    """A cast, under the combat log name."""
    if name.startswith("item_"):
        return dota.items().get(name.removeprefix("item_"), {}).get("dname") or name
    return dota.ability_name(name)


def around(frame, idx):
    """Who is how far from the player in one frame."""
    report_units = frame["units"]
    me = report_units[idx]
    near = {}
    for n, u in enumerate(report_units):
        if n == idx or u[6]:
            continue
        d = math.dist(u[1:3], me[1:3])
        band = "до 900" if d <= 900 else "900-1800" if d <= 1800 else "дальше"
        hidden = u[3] != me[3] and u[me[3] + 2] != 1
        near.setdefault((u[3] == me[3], band), []).append((n, hidden))
    return near


def digest(key, start, end):
    """The fight from a few seconds before it to a few after, at most a minute."""
    first = max(0, start - 6)
    w = window(key, first, min(first + 60, end + 3))
    report = json.loads((DATA / (key + ".report")).read_text())
    players, idx = report["players"], report["player"]
    last = w["frames"][-1]["t"]

    def hero(n):
        return players[n]["hero"] + ("" if players[n]["ally"] else " (враг)") if n != idx else "Я"

    out = [f"Драка {clock(start)}-{clock(end)}. Я играл за {players[idx]['hero']}."]
    for ally, title in ((True, "Мои"), (False, "Враги")):
        out.append(f"{title}: " + ", ".join(p["hero"] for p in players if p["ally"] == ally))
    lead = report.get("lead") or []
    if lead:
        out.append(f"Перевес моей команды по золоту перед дракой: {lead[min(len(lead) - 1, int(start) // 60)]}")
    details = habits.match_data(key)
    if details["available"]:
        out.append("Крупные предметы к началу драки:")
        for n, p in enumerate(details["players"]):
            owned = [x["name"] for x in p["timings"] if x["time"] <= start]
            if owned:
                out.append(f"- {hero(n)}: {', '.join(owned)}")

    lines, again = [], {}
    for t, who, name, target, _ in w.get("casts") or []:
        if first <= t <= last and not name.startswith(NOISE):
            # Toggles and charges repeat every second: one line is enough.
            repeat = t - again.get((who, name, target), -STEP) < STEP
            again[who, name, target] = t
            if repeat:
                continue
            on = f" на {hero(target)}" if target >= 0 and target != who else ""
            lines.append((t, f"{hero(who)}: жмёт {pressed(name)}{on}"))
    flags = {}
    for t, who, now, *_ in w.get("states") or []:
        new = [CONTROL[f] for f in now if f in CONTROL and f not in flags.get(who, ())]
        flags[who] = now
        if new and first <= t <= last:
            lines.append((t, f"{hero(who)}: {', '.join(new)}"))
    for n, p in enumerate(players):
        for t, killer in p["dead"]:
            if first <= t <= last:
                lines.append((t, f"{hero(n)}: смерть, добил {killer}"))

    shot = first
    for f in w["frames"]:
        if f["t"] < shot:
            continue
        shot = f["t"] + STEP
        if "dead" in f["flags"]:
            lines.append((f["t"], "СНИМОК: я мёртв"))
            continue
        ready = [button(name) for name, b in f["buttons"].items() if b[0] == "possible"]
        text = f"СНИМОК: у меня HP {f['hp']}, маны {f['mana']}; готово: {', '.join(ready) or 'ничего'}"
        for (ally, band), found in sorted(around(f, idx).items(), key=lambda x: (not x[0][0], x[0][1])):
            names = ", ".join(players[n]["hero"] + (" (не виден)" if hidden else "") for n, hidden in found)
            text += f"; {'свои' if ally else 'враги'} {band}: {names}"
        lines.append((f["t"], text))

    out.append("\nПо секундам:")
    out += [f"{clock(t)} {text}" for t, text in sorted(lines, key=lambda x: x[0])]
    if "casts" not in w:
        out.append("Чужие прожатия для этого матча не записаны: не делай выводов о том, что враги нажали.")
    return "\n".join(out)
