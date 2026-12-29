"""Current game facts for the coach, so it doesn't answer from memory: items, neutrals, heroes, matchups, meta."""

import collections, functools, io, json, logging, math, re, threading, time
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


def abilities():
    return opendota("abilities.json", "constants/abilities", 7)


def ability_name(key):
    return (abilities().get(key) or {}).get("dname") or key


MISS = re.compile("evasion|miss_chance|miss_rate|blind_pct")
# The constants name evasion here too, but it is no reason to buy Monkey King Bar: Phantom Rush has it only for the
# dash to the target, and Snapfire's miss chance is on her own attacks.
NOT_EVASION = {"phantom_lancer_phantom_edge", "snapfire_buckshot"}


def upgrades(unit):
    """{ability name: what it takes to have it} for the abilities only an Aghanim upgrade gives."""
    return {
        x[f"{kind}_skill_name"]: f"Aghanim's {kind.title()}"
        for x in opendota("aghs_desc.json", "constants/aghs_desc", 7) if x["hero_name"] == unit
        for kind in ("shard", "scepter") if x.get(f"{kind}_new_skill")
    }


def aghanim(unit):
    """What the Scepter and the Shard give this hero: from memory the model called Slark's Scepter mobility."""
    got = next((x for x in opendota("aghs_desc.json", "constants/aghs_desc", 7) if x["hero_name"] == unit), {})
    lines = [
        f"{kind.title()} ({got.get(f'{kind}_skill_name')}): {got[f'{kind}_desc']}"
        for kind in ("scepter", "shard") if got.get(f"{kind}_desc")
    ]
    return "AGHANIM ТВОЕГО ГЕРОЯ:\n" + "\n".join(lines) if lines else ""


def ability_list(unit):
    """A hero's abilities as the current patch has them: damage type, BKB, cooldown, what they do."""
    kits, every = opendota("hero_abilities.json", "constants/hero_abilities", 7), abilities()
    later = upgrades(unit)
    return [
        {
            "name": a["dname"],
            **({"only_with": later[a["dname"]]} if a["dname"] in later else {}),
            "damage": a.get("dmg_type"),
            "pierces_bkb": a.get("bkbpierce"),
            "dispellable": a.get("dispellable"),
            "cooldown": a.get("cd"),
            "does": (a.get("desc") or "")[:220],
        }
        for key in (kits.get(unit) or {}).get("abilities", [])
        if (a := every.get(key) or {}).get("dname")
    ]


def matchup(units):
    """The abilities of these heroes, a line each: without them the coach sent a magic burst into Fate's Edict."""
    names = {x["name"]: x["localized_name"] for x in heroes().values()}
    out = []
    for unit in units:
        lines = []
        for a in ability_list(unit):
            tags = ", ".join(filter(None, (
                a["damage"] if isinstance(a["damage"], str) else None,
                "сквозь BKB" if a["pierces_bkb"] == "Yes" else None,
                f"только с {a['only_with']}" if "only_with" in a else None,
            )))
            lines.append(f"- {a['name']}{f' ({tags})' if tags else ''}: {a['does']}")
        out.append(f"{names.get(unit, unit)}:\n" + "\n".join(lines))
    return "\n".join(out)


def skill_kit(unit):
    """The hero's three basic abilities, the ones skill points go into."""
    kits, every = opendota("hero_abilities.json", "constants/hero_abilities", 7), abilities()
    return [
        key for key in (kits.get(unit) or {}).get("abilities", [])[:3]
        if key != "generic_hidden" and not (every.get(key) or {}).get("is_innate")
    ]


def evasion(unit):
    """The hero's abilities that make attacks miss, told by the attribute names of the game constants."""
    kits, every = opendota("hero_abilities.json", "constants/hero_abilities", 7), abilities()
    found = [
        every[key].get("dname") or key
        for key in (kits.get(unit) or {}).get("abilities", [])
        if key not in NOT_EVASION and any(MISS.search(x.get("key", "")) and re.search("[1-9]", str(x.get("value")))
                                          for x in (every.get(key) or {}).get("attrib", []))
    ]
    # Ring Master without a Shard has no Spotlight: the player was sent for Monkey King Bar against it.
    later = upgrades(unit) if found else {}
    return [name for name in found if name not in later]


def evasive_items(gear):
    """Which of these items (in-game names, comma separated) make attacks miss: Radiance and Butterfly are no ability."""
    found = set(gear.split(", "))
    return [
        x["dname"] for x in items().values()
        if x.get("dname") in found
        and any(a.get("key") in ("evasion", "bonus_evasion") and re.match("[1-9]", str(a.get("value"))) for a in x.get("attrib") or [])
    ]


def cooldown(key):
    """Base cooldown of an ability at its highest level, 0 if unknown."""
    value = (abilities().get(key) or {}).get("cd") or 0
    return float(value[-1] if isinstance(value, list) else value)


def ability_key(name):
    """The constants key of an ability, from the class name a replay uses."""
    known = opendota("abilities.json", "constants/abilities", 7)
    p = plain(name)
    hit = next((key for key in known if plain(key) == p), None)
    if hit:
        return hit
    if "_" in name:
        hero, rest = name.split("_", 1)
        hp, rp = plain(hero), plain(rest)
        hit = next(
            (
                key
                for key, info in known.items()
                if plain(key).startswith(hp) and plain(info.get("dname") or "") == rp
            ),
            None,
        )
        if hit:
            return hit
    return name


def is_ultimate(name):
    """An active ultimate worth pressing in a fight, given its replay class name."""
    known = abilities()
    key = ability_key(name)
    info = known.get(key) or {}
    beh = info.get("behavior")
    if beh == "Passive" or (isinstance(beh, list) and "Passive" in beh and not (set(beh) - {"Passive", "Hidden"})):
        return False
    value = info.get("cd") or 0
    try:
        cd = float(value[-1] if isinstance(value, list) else value)
    except (TypeError, ValueError, IndexError):
        cd = 0.0
    return cd >= 30


def art_box(unit):
    """Where the hero is inside the square of its 3D render: left, top, right, bottom as shares of the side."""
    name = unit.removeprefix("npc_dota_hero_")
    if not re.fullmatch(r"[a-z_]{2,40}", name):
        raise ValueError("Unknown hero")
    file = DATA / "art.json"
    known = json.loads(file.read_text()) if file.exists() else {}
    if not isinstance(known.get(name), list):  # an older copy kept one number
        answer = httpx.get(f"{CDN}/apps/dota2/videos/dota_react/heroes/renders/{name}.png", timeout=16)
        answer.raise_for_status()
        alpha = Image.open(io.BytesIO(answer.content)).getchannel("A")
        box = alpha.point(lambda a: 255 if a > 40 else 0).getbbox()
        box = box or (0, 0, *alpha.size)
        known[name] = [round(edge / side, 3) for edge, side in zip(box, alpha.size * 2)]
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


# The game renamed the hero, the constants keep the old name.
RENAMED = {"outworlddestroyer": "outworlddevourer"}


def find_hero(name):
    wanted = RENAMED.get(plain(name), plain(name))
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


def pictures(paths):
    """Icons of the game by their CDN paths, kept on disk: {path: picture}, without those that are not there."""

    def one(path):
        file = DATA / "icons" / "-".join(path.split("?")[0].split("/")[-2:])
        if not file.exists():
            answer = httpx.get(CDN + path, timeout=16)
            if answer.status_code != 200:
                return path, None
            file.parent.mkdir(exist_ok=True)
            tmp = file.with_name(f"{file.name}.{threading.get_ident()}.tmp")
            tmp.write_bytes(answer.content)
            tmp.replace(file)
        return path, Image.open(file).convert("RGB")

    with ThreadPoolExecutor(8) as pool:
        return {path: picture for path, picture in pool.map(one, set(paths)) if picture}


@functools.cache
def item_icons():
    """(every item's icon by key, the keys that go in the neutral slot)."""
    shop = {k: v for k, v in items().items() if v.get("dname") and v.get("img") and not k.startswith("recipe")}
    got = pictures(v["img"] for v in shop.values())
    return {k: got[v["img"]] for k, v in shop.items() if v["img"] in got}, {k for k, v in shop.items() if not v.get("cost")}


@functools.cache
def ability_icons():
    """The ability icons of every hero: {unit: [pictures]}."""
    kits, every = opendota("hero_abilities.json", "constants/hero_abilities", 7), abilities()
    paths = {
        unit: [every[a]["img"] for a in kit.get("abilities", []) if a != "generic_hidden" and every.get(a, {}).get("img")]
        for unit, kit in kits.items()
    }
    got = pictures(path for found in paths.values() for path in found)
    return {unit: [got[p] for p in found if p in got] for unit, found in paths.items() if any(p in got for p in found)}


def reference():
    """The labelled item icons the screenshots are read against."""
    try:
        return [("jpg", sheet())]
    except Exception as e:
        logging.getLogger("coach").warning("Item sheet failed", exc_info=True)
        return []


def dispel(item):
    """What the item dispels and whether its own effect can be dispelled. The cut descriptions lose both."""
    out = []
    if gives := re.search(r"Dispel Type: (Basic|Strong)", effects(item, 2000)):
        out.append("даёт " + ("обычное" if gives[1] == "Basic" else "сильное") + " развеивание")
    took = {"Yes": "эффект снимается развеиванием", "Strong Dispels Only": "эффект снимается только сильным развеиванием",
            "No": "эффект не снимается"}.get(item.get("dispellable"))
    if took:
        out.append(took)
    return " [" + "; ".join(out) + "]" if out else ""


def neutrals():
    """Neutral artifacts and enchantments seen in the matches stored here, most used first."""
    seen = collections.Counter()
    # The last forty matches show every artifact in play; reading all of them grows with each game played.
    for file in sorted(DATA.glob("[0-9]*.json"), key=lambda f: f.stat().st_mtime)[-40:]:
        for player in json.loads(file.read_text()).get("players", []):
            for entry in player.get("neutral_item_history") or []:
                seen.update(x for x in (entry.get("item_neutral"), entry.get("item_neutral_enhancement")) if x)
    return [name for name, _ in seen.most_common()]


def describe(found):
    """What these items do (by in-game name), leaving out bare parts: what they give is in their price."""
    lines = {
        x["dname"]: f"{x['dname']}: {' '.join(a.get('description', '') for a in x.get('abilities') or [])[:220]}".replace("\n", " ")
        for x in items().values() if x.get("dname") in found and x.get("abilities") and (x.get("components") or not x.get("cost"))
    }
    return "ЧТО ДЕЛАЮТ ПРЕДМЕТЫ ЭТОЙ КАТКИ:\n" + "\n".join(lines[name] for name in sorted(lines)) if lines else ""


# The constants keep items long removed from the game and mark none of them.
GONE = {
    "necronomicon", "necronomicon_2", "necronomicon_3", "wraith_pact", "stout_shield", "poor_mans_shield", "trident",
    "tome_of_knowledge", "pocket_roshan", "courier", "flying_courier", "cheese", "refresher_shard", "famango",
    "royale_with_cheese", "dagon_2", "dagon_3", "dagon_4", "dagon_5", "aghanims_shard_roshan", "ultimate_scepter_roshan",
    "tango_single", "ward_observer",
}
_catalog = [0.0, ""]


def catalog():
    """Every item of the current patch with its price and parts, for the system prompt."""
    # Rebuilt once in a quarter of an hour: it reads every stored match, and each question needs it.
    if time.time() - _catalog[0] > 900:
        _catalog[:] = time.time(), _build_catalog()
    return _catalog[1]


def _build_catalog():
    shop = items()
    # Recipes change with patches: from memory the model sent the player to buy a part that is no longer one.
    def parts(name, item):
        named = [shop.get(p, {}).get("dname") or p for p in item.get("components") or []]
        # The recipe is no component: without its price the model guessed what an upgrade costs, and guessed wrong.
        recipe = shop.get("recipe_" + name, {}).get("cost")
        return ", ".join(named + ([f"рецепт {recipe}"] if recipe else []))

    # No effects here: with them the list was 37 thousand letters, four fifths of everything the model was given, and
    # the match drowned in it. What the items of this match do is told beside their owners, the rest by item_info.
    bought = sorted(
        (x["dname"], x["cost"], dispel(x) + (f" (из {parts(name, x)})" if x.get("components") else ""))
        for name, x in shop.items()
        if x.get("cost") and x.get("dname") and not name.startswith("recipe") and name not in GONE
    )
    found = [(shop[n]["dname"], effects(shop[n], 260)) for n in neutrals() if shop.get(n, {}).get("dname")]
    return (
        "Предметы текущего патча, цены и из чего собираются (что делает предмет, проверяй через item_info):\n"
        + "\n".join(f"{name} {cost}{text}" for name, cost, text in bought)
        + "\n\nНейтральные артефакты и зачарования (не покупаются: крафтятся из Madstone; "
        "игрок носит один артефакт и одно зачарование):\n"
        + "\n".join(f"{name}: {text}" for name, text in found)
    )


def names():
    """In-game English names of heroes, items and abilities with their pictures, for icons in answers."""
    # Abilities too, or "Blink Strike" reads as the Blink item. Items and heroes win a shared name.
    out = {
        x["dname"]: CDN + x["img"]
        for x in abilities().values()
        # "+250 Gold", "Cold Snap (AD)", "APPLICATION DAMAGE:" are data rows, not names anybody writes.
        if x.get("dname") and x.get("img") and not re.search(r"^\+|[(:]", x["dname"])
    }
    out.update({x["dname"]: CDN + x["img"] for n, x in items().items() if x.get("dname") and not n.startswith("recipe")})
    out.update({x["localized_name"]: CDN + x["img"] for x in heroes().values()})
    return out


def install(server):
    @server.tool()
    def hero_info(names: list[str]) -> list[dict]:
        """Abilities of heroes (English names): damage type, whether they pierce BKB (spell immunity), dispel, cooldown. Ask for all enemies at once."""
        out = []
        for name in names[:10]:
            hero = find_hero(name)
            out.append(
                {"hero": hero["localized_name"], "attack": hero.get("attack_type"), "roles": hero.get("roles"),
                 "abilities": ability_list(hero["name"])}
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
            {"name": x["dname"], "cost": x.get("cost"), "does": effects(x, 600) + dispel(x), "notes": (x.get("notes") or "")[:300],
             "components": x.get("components")}
            for x in items().values()
            if x.get("dname") and plain(x["dname"]) in wanted
        ]
