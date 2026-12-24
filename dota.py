"""Current game facts for the coach, so it doesn't answer from memory: items, neutrals, heroes, matchups, meta."""

import collections, io, json, math, re, time
from concurrent.futures import ThreadPoolExecutor

import httpx
from PIL import Image, ImageDraw, ImageFont

from replay import DATA, opendota, store

CDN = "https://cdn.cloudflare.steamstatic.com"
TOOLS = ("hero_info", "hero_counters", "hero_meta", "hero_builds", "item_info")


def items():
    return opendota("shop.json", "constants/items", 7)


def heroes():
    return opendota("heroes.json", "constants/heroes", 7)


def ability_name(key):
    return (opendota("abilities.json", "constants/abilities", 7).get(key) or {}).get("dname") or key


def cooldown(key):
    """Base cooldown of an ability at its highest level, 0 if unknown."""
    value = (opendota("abilities.json", "constants/abilities", 7).get(key) or {}).get("cd") or 0
    return float(value[-1] if isinstance(value, list) else value)


def ability_key(name):
    """The constants key of an ability, from the class name a replay uses."""
    known = opendota("abilities.json", "constants/abilities", 7)
    return next((key for key in known if plain(key) == plain(name)), name)


def is_ultimate(name):
    """An ultimate worth pressing in a fight, given its replay class name."""
    return cooldown(ability_key(name)) >= 30


def art_top(unit):
    """How far below the top of its picture a hero's 3D render starts, as a share of the height."""
    name = unit.removeprefix("npc_dota_hero_")
    if not re.fullmatch(r"[a-z_]{2,40}", name):
        raise ValueError("Unknown hero")
    file = DATA / "art.json"
    known = json.loads(file.read_text()) if file.exists() else {}
    if name not in known:
        answer = httpx.get(f"{CDN}/apps/dota2/videos/dota_react/heroes/renders/{name}.png", timeout=16)
        answer.raise_for_status()
        alpha = Image.open(io.BytesIO(answer.content)).getchannel("A")
        box = alpha.point(lambda a: 255 if a > 40 else 0).getbbox()
        known[name] = round(box[1] / alpha.height, 3) if box else 0
        store(file, known)
    return known[name]


def sheet():
    """Every item icon with its name on one picture. Without it the model misreads inventories."""
    file = DATA / "item-sheet.jpg"
    if file.exists() and time.time() - file.stat().st_mtime < 7 * 86400:
        return file.read_bytes()
    loose = set(neutrals())
    wanted = sorted(
        (x["dname"], x["img"])
        for name, x in items().items()
        if x.get("dname") and x.get("img") and not name.startswith("recipe")
        and ((x.get("cost") or 0) >= 400 or name in loose)
    )

    def icon(entry):
        answer = httpx.get(CDN + entry[1], timeout=16)
        if answer.status_code != 200:
            return entry[0], None
        return entry[0], Image.open(io.BytesIO(answer.content)).convert("RGB").resize((88, 64))

    with ThreadPoolExecutor(8) as pool:
        found = [(name, picture) for name, picture in pool.map(icon, wanted) if picture]
    columns, width, height = 10, 132, 84
    canvas = Image.new("RGB", (columns * width, math.ceil(len(found) / columns) * height), "#111")
    draw, font = ImageDraw.Draw(canvas), ImageFont.load_default(size=11)
    for n, (name, picture) in enumerate(found):
        x, y = n % columns * width, n // columns * height
        canvas.paste(picture, (x + 22, y + 2))
        draw.text((x + width / 2, y + 74), name[:22], fill="white", font=font, anchor="mm")
    tmp = file.with_name(file.name + ".tmp")
    canvas.save(tmp, "JPEG", quality=90)
    tmp.replace(file)
    return file.read_bytes()


def plain(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def find_hero(name):
    wanted = plain(name)
    for hero in heroes().values():
        if wanted in (plain(hero["localized_name"]), plain(hero["name"].removeprefix("npc_dota_hero_"))):
            return hero
    raise ValueError("Unknown hero: " + name + ". Use the English in-game name.")


def effects(item, limit):
    """Stats and what the item does, in one line."""
    stats = [
        a["display"].replace("{value}", str(a.get("value")))
        for a in item.get("attrib") or []
        if a.get("display")
    ]
    does = [a.get("description", "") for a in item.get("abilities") or []]
    return " ".join(stats + does).replace("\n", " ")[:limit]


def neutrals():
    """Neutral artifacts and enchantments seen in the matches stored here, most used first."""
    seen = collections.Counter()
    for file in DATA.glob("[0-9]*.json"):
        for player in json.loads(file.read_text()).get("players", []):
            for entry in player.get("neutral_item_history") or []:
                seen.update(x for x in (entry.get("item_neutral"), entry.get("item_neutral_enhancement")) if x)
    return [name for name, _ in seen.most_common()]


def catalog():
    """Every item of the current patch with its effect, for the system prompt."""
    shop = items()
    bought = sorted(
        (x["dname"], x["cost"], effects(x, 110))
        for name, x in shop.items()
        if x.get("cost") and x.get("dname") and not name.startswith("recipe")
    )
    found = [(shop[n]["dname"], effects(shop[n], 130)) for n in neutrals() if shop.get(n, {}).get("dname")]
    return (
        "Предметы текущего патча (цена, эффект):\n"
        + "\n".join(f"{name} {cost}: {text}" for name, cost, text in bought)
        + "\n\nНейтральные артефакты и зачарования (не покупаются: крафтятся из Madstone; "
        "игрок носит один артефакт и одно зачарование):\n"
        + "\n".join(f"{name}: {text}" for name, text in found)
    )


def names():
    """In-game English names of heroes and items with their pictures, for icons in answers."""
    out = {x["dname"]: CDN + x["img"] for n, x in items().items() if x.get("dname") and not n.startswith("recipe")}
    out.update({x["localized_name"]: CDN + x["img"] for x in heroes().values()})
    return out


def install(server):
    @server.tool()
    def hero_info(names: list[str]) -> list[dict]:
        """Abilities of heroes (English names): damage type, whether they pierce BKB (spell immunity), dispel, cooldown. Ask for all enemies at once."""
        kits = opendota("hero_abilities.json", "constants/hero_abilities", 7)
        every = opendota("abilities.json", "constants/abilities", 7)
        out = []
        for name in names[:10]:
            hero = find_hero(name)
            abilities = []
            for key in kits.get(hero["name"], {}).get("abilities", []):
                a = every.get(key) or {}
                if a.get("dname"):
                    abilities.append(
                        {
                            "name": a["dname"],
                            "damage": a.get("dmg_type"),
                            "pierces_bkb": a.get("bkbpierce"),
                            "dispellable": a.get("dispellable"),
                            "cooldown": a.get("cd"),
                            "does": (a.get("desc") or "")[:220],
                        }
                    )
            out.append(
                {"hero": hero["localized_name"], "attack": hero.get("attack_type"), "roles": hero.get("roles"),
                 "abilities": abilities}
            )
        return out

    @server.tool()
    def hero_counters(name: str) -> dict:
        """Win rate of a hero against others in recent professional games. Samples are small: treat as a hint."""
        hero = find_hero(name)
        by_id = {x["id"]: x["localized_name"] for x in heroes().values()}
        rows = sorted(
            (round(100 * r["wins"] / r["games_played"]), r["games_played"], by_id.get(r["hero_id"], "?"))
            for r in opendota(f"matchups-{hero['id']}.json", f"heroes/{hero['id']}/matchups", 3)
            if r["games_played"] >= 6
        )
        shape = lambda part: [{"against": n, "winrate": w, "games": g} for w, g, n in part]
        return {"hero": hero["localized_name"], "bad_against": shape(rows[:8]), "good_against": shape(rows[-8:][::-1])}

    @server.tool()
    def hero_meta(role: str = "") -> list[dict]:
        """Strongest heroes now by win rate in public games. role: Carry, Support, Initiator, Nuker, Durable, Disabler, Pusher, Escape."""
        rows = []
        stats = opendota("hero_stats.json", "heroStats", 1)
        total = sum(h.get("pub_pick") or 0 for h in stats) / 10 or 1
        for h in stats:
            if h.get("pub_pick") and (not role or role.capitalize() in h.get("roles", [])):
                rows.append(
                    {"hero": h["localized_name"], "winrate": round(100 * h["pub_win"] / h["pub_pick"], 1),
                     "picked_in_percent_of_games": round(100 * h["pub_pick"] / total, 1)}
                )
        return sorted(rows, key=lambda r: -r["winrate"])[:20]

    @server.tool()
    def hero_builds(name: str) -> dict:
        """Items professionals buy on a hero, by game phase, most frequent first."""
        hero = find_hero(name)
        by_id = {x["id"]: x.get("dname") for x in items().values()}
        phases = opendota(f"popularity-{hero['id']}.json", f"heroes/{hero['id']}/itemPopularity", 30)
        return {
            "hero": hero["localized_name"],
            **{
                phase.removesuffix("_items"): [
                    by_id[int(i)] for i, _ in sorted(found.items(), key=lambda x: -x[1])[:12] if by_id.get(int(i))
                ]
                for phase, found in phases.items()
            },
        }

    @server.tool()
    def item_info(names: list[str]) -> list[dict]:
        """Full description of items by English name, including neutral artifacts and enchantments."""
        wanted = {plain(n) for n in names[:12]}
        return [
            {"name": x["dname"], "cost": x.get("cost"), "does": effects(x, 600), "notes": (x.get("notes") or "")[:300],
             "components": x.get("components")}
            for x in items().values()
            if x.get("dname") and plain(x["dname"]) in wanted
        ]
