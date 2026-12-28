from pathlib import Path
import bz2, gzip, json, logging, math, os, re, shutil, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor
import httpx, zstandard
from starlette.responses import JSONResponse, FileResponse
from starlette.routing import Route, Mount
from starlette.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

# A friend's process gets a folder of its own: see friends.py.
DATA = Path(os.getenv("DATA_DIR", "/data"))
# Whose matches these are. Set in .env, never in the code.
ACCOUNT = int(os.getenv("DOTA_ACCOUNT_ID") or 0)
ME = "@me"  # asks for the hero of that account
DETAIL = 5  # version of the fields in summary() and builds(); raising it rebuilds stored reports
WEB = Path(__file__).parent / "web"  # static export of the Next.js app
pool = ThreadPoolExecutor(max_workers=1)
jobs = {}
lock = threading.Lock()


def download(mid, url):
    if not re.fullmatch(
        r"https?://replay\d+\.valve\.net/570/"
        + str(mid)
        + r"_\d+\.dem(?:\.bz2|\.zst)?",
        url or "",
    ):
        raise ValueError(
            "Нет ссылки Valve. Запросите парсинг OpenDota или проверьте доступность записи."
        )
    dst = DATA / f"{mid}.dem"
    tmp = DATA / "incoming"
    dem = DATA / "unpacked"
    try:
        if shutil.disk_usage(DATA).free < 3_000_000_000:
            raise ValueError("Мало места для повтора")
        with (
            httpx.stream("GET", url, timeout=30, follow_redirects=False) as res,
            tmp.open("wb") as f,
        ):
            res.raise_for_status()
            for chunk in res.iter_bytes(262144):
                if f.tell() + len(chunk) > 450_000_000:
                    raise ValueError("Большой архив")
                f.write(chunk)
        with tmp.open("rb") as raw, dem.open("wb") as f:
            magic = raw.read(4)
            raw.seek(0)
            if magic == bytes.fromhex("28b52ffd"):
                reader = zstandard.ZstdDecompressor(
                    max_window_size=134217728
                ).stream_reader(raw)
            elif magic.startswith(b"BZh"):
                reader = bz2.BZ2File(raw)
            else:
                reader = raw
            with reader:
                while data := reader.read(262144):
                    if f.tell() + len(data) > 1_500_000_000:
                        raise ValueError("Слишком большой реплей")
                    f.write(data)
        with dem.open("rb") as f:
            if f.read(8) != b"PBDEMS2\0":
                raise ValueError("Это не реплей Source 2")
        dem.replace(dst)
    finally:
        tmp.unlink(missing_ok=True)
        dem.unlink(missing_ok=True)


def open_timeline(path):
    """The text read out of a replay, packed or (from before it was) plain."""
    with path.open("rb") as f:
        packed = f.read(2) == b"\x1f\x8b"
    return gzip.open(path, "rt") if packed else path.open()


def pack_timeline(source, path):
    """Stores it packed: tens of megabytes of numbers per match shrink several times, and nothing was deleting them."""
    part = path.with_name(path.name + ".gz-part")
    try:
        with source.open("rb") as raw, gzip.open(part, "wb", compresslevel=5) as out:
            shutil.copyfileobj(raw, out)
        os.utime(part, (source.stat().st_atime, source.stat().st_mtime))
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


def pack_old_timelines():
    for path in DATA.glob("*-[0-9].txt"):
        try:
            with path.open("rb") as f:
                packed = f.read(2) == b"\x1f\x8b"
            if not packed:
                pack_timeline(path, path)
        except OSError:
            logging.getLogger("coach").warning("Не сжал %s", path.name, exc_info=True)


def store(path, x):
    # The whole name, so that x.report and x.ai written at once don't share a temporary file.
    # A random part: the two instances share /codex and write mcp.json at the same moment on start.
    tmp = path.with_name(f"{path.name}.{os.urandom(4).hex()}.tmp")
    tmp.write_text(json.dumps(x, ensure_ascii=False))
    tmp.replace(path)


def own(key):
    """The player's own hero, not somebody else's from the same game."""
    mid, idx = key.split("-")
    try:
        synced = json.loads((DATA / "sync-state.json").read_text()).get(mid)
    except (OSError, ValueError):
        synced = None
    if synced and synced.get("done") == key:
        return True
    meta = DATA / f"{mid}.json"
    if meta.exists():
        return json.loads(meta.read_text())["players"][int(idx)].get("account_id") == ACCOUNT
    # Not parsed by OpenDota yet: only the sync knows, and it imports nothing but the player's own hero.
    return synced is not None and synced.get("done") in (None, "summary")


def listed(key):
    """Own matches and the ones added by hand. The coach's looks through other heroes' eyes stay out."""
    return (DATA / (key + ".added")).exists() or own(key)


def remove(key):
    """Deletes a match from disk, with whatever was only looked at from the same game."""
    mid = key.split("-")[0]
    others = {f.stem for f in DATA.glob(mid + "-*.report")} - {key}
    hidden = {k for k in others if not listed(k)}
    for k in {key} | hidden:
        for f in DATA.glob(k + ".*"):
            f.unlink(missing_ok=True)
        shutil.rmtree(DATA / "chat" / k, ignore_errors=True)
    if others == hidden:
        for f in DATA.glob(mid + ".*"):
            f.unlink(missing_ok=True)


def summary(m, idx):
    ps = m["players"]
    team = range(5) if idx < 5 else range(5, 10)
    sign = 1 if idx < 5 else -1
    lead = [x * sign for x in m.get("radiant_gold_adv") or []]
    own = "goodguys" if idx < 5 else "badguys"
    towers = [
        (e["time"], e["key"].split(own + "_")[-1])
        for e in m.get("objectives") or []
        if e.get("type") == "building_kill" and own in e.get("key", "")
    ]
    deaths = {p["unit"]: [] for p in ps}
    for q in ps:
        for e in q.get("kills_log") or []:
            if e["key"] in deaths:
                deaths[e["key"]].append((e["time"], q["hero"]))
    rows = []
    for i, p in enumerate(ps):
        ds = sorted(deaths[p["unit"]])
        bb = [e["time"] for e in p.get("buyback_log") or []]
        row = {
            k: p.get(k)
            for k in (
                "hero unit kills deaths assists hero_damage tower_damage net_worth gold_per_min last_hits "
                # What supports and frontliners do, for the contribution verdict.
                "obs_placed sen_placed observer_kills sentry_kills camps_stacked stuns hero_healing"
            ).split()
        }
        # What happened inside teamfights: there, unlike in totals, effort and kill taking look different.
        mine = [f["players"][i] for f in m.get("teamfights") or []]
        casts = [sum((f.get("ability_uses") or {}).values()) + sum((f.get("item_uses") or {}).values()) for f in mine]
        row.update(
            hero_id=p.get("hero_id"),
            fight_damage=sum(f.get("damage") or 0 for f in mine),
            fight_healing=sum(f.get("healing") or 0 for f in mine),
            fight_casts=sum(casts),
            fight_kills=sum(sum((f.get("killed") or {}).values()) for f in mine),
            fights_in=sum(
                (f.get("damage") or 0) + (f.get("healing") or 0) > 500 or n >= 3 for f, n in zip(mine, casts)
            ),
            damage_taken=sum((p.get("damage_taken") or {}).values()),
            ally=i in team,
            me=i == idx,
            dead=ds,
            buybacks=bb,
            quick=[(b, t) for b in bb for t, _ in ds if 0 < t - b <= 45],
            losses=[
                (t, k)
                for t, _ in ds
                if i in team
                and (k := next((b for u, b in towers if 0 < u - t <= 60), None))
            ],
        )
        rows.append(row)
    swings = []
    for i in sorted(range(2, len(lead)), key=lambda i: lead[i] - lead[i - 2]):
        if any(abs(i - s["minute"]) < 3 for s in swings) or lead[i] >= lead[i - 2]:
            continue
        swings.append(
            dict(
                minute=i,
                lost=lead[i - 2] - lead[i],
                buildings=[k for t, k in towers if (i - 2) * 60 < t <= i * 60],
                deaths=sorted(
                    (t, rows[j]["hero"], q)
                    for j in team
                    for t, q in rows[j]["dead"]
                    if (i - 2) * 60 < t <= i * 60
                ),
            )
        )
        if len(swings) == 3:
            break
    return dict(
        id=m["match_id"],
        start=m["start_time"],
        duration=m["duration"],
        player=idx,
        team=2 if idx < 5 else 3,
        won=m["radiant_win"] == (idx < 5),
        score=[m["radiant_score"], m["dire_score"]][::sign],
        lead=lead,
        swings=swings,
        players=rows,
        parsed=bool(m.get("version")),
        fights=[[t["start"], t["end"]] for t in m.get("teamfights") or []],
    )


parsed = {}  # file -> (mtime, what is in it): the game asks several times a second
refreshing = {}  # file -> when its refresh was last started


def fetch_opendota(file, path):
    data = httpx.get("https://api.opendota.com/api/" + path, timeout=16).raise_for_status().json()
    store(file, data)
    time.sleep(1.1)  # the free API allows 60 calls a minute


def refresh_opendota(file, path):
    try:
        fetch_opendota(file, path)
    except Exception:
        logging.getLogger("coach").warning("OpenDota не обновил %s, беру старое", file.name, exc_info=True)


def opendota(name, path, days):
    """A public OpenDota answer kept on disk for a while. The callers share it and must not change it.

    Only a missing answer is waited for: an outdated one is returned at once and refreshed aside,
    so that OpenDota being slow or down never stops the game being followed."""
    file = DATA / name
    if not file.exists():
        fetch_opendota(file, path)
    elif time.time() - file.stat().st_mtime > days * 86400 and time.time() - refreshing.get(file, 0) > 600:
        refreshing[file] = time.time()
        threading.Thread(target=refresh_opendota, args=(file, path), daemon=True).start()
    stamp = file.stat().st_mtime_ns
    if parsed.get(file, (None,))[0] != stamp:
        parsed[file] = stamp, json.loads(file.read_text())
    return parsed[file][1]


def odd_items(bought, shop, popularity):
    """Finished items that players of this hero practically never buy."""
    base = lambda name: re.sub(r"_[2-5]$", "", name)
    counts = {}
    for phase in popularity.values():
        for item, n in phase.items():
            counts[int(item)] = counts.get(int(item), 0) + n
    usual = max(
        (n for phase in ("mid_game_items", "late_game_items") for n in (popularity.get(phase) or {}).values()),
        default=0,
    )
    if usual < 20:  # too few games of this hero to judge
        return []
    owned = {}
    for name in bought:
        item = shop.get(name)
        if item and item.get("dname") and not name.startswith("recipe"):
            owned[base(name)] = max(owned.get(base(name), 0), item.get("cost") or 0)
    parts = {c for name in owned for c in (shop.get(name, {}).get("components") or [])}
    seen = lambda name: sum(counts.get(v["id"], 0) for k, v in shop.items() if base(k) == name)
    return [
        [shop[name]["dname"], cost]
        for name, cost in owned.items()
        if cost >= 1800 and name in shop and name not in parts and seen(name) < usual * 0.05
    ]


def judge(report, candidates, builds_of):
    """The statistics only nominate. Professionals skip most late items, so the model has the last word.

    candidates are (player index, item name), builds_of the costly items of each player in buying order.
    Returns {number of the candidate: why it makes no sense}.
    """
    import chat  # here, not at the top: chat imports this module

    players = report["players"]
    rows = "\n".join(
        f"{n}. {players[i]['hero']}: {name}. Вся его сборка: {', '.join(builds_of[i])}. Враги: "
        + ", ".join(p["hero"] for p in players if p["ally"] != players[i]["ally"])
        for n, (i, name) in enumerate(candidates)
    )
    answer = chat.ask(
        "Паблик-матч Dota 2. Ниже покупки, которые профессионалы на этих героях почти не делают. По каждой реши, "
        "работает ли предмет на этом герое. Смотри на всю сборку: набор дорогих предметов, которые тянут героя туда, "
        "где он слаб, отмечай целиком. Отмечай, если предмет не усиливает то, чем герой воюет: его статы и активка "
        "этому герою почти ничего не дают, а за те же деньги был очевидно полезный вариант. Например Dagon на герое, "
        "который не строится на прокасте, Yasha and Kaya на герое без заметного магического урона, Dragon Lance в "
        "ближнем бою. Не отмечай защитные и контр-предметы (Black King Bar, Force Staff, Glimmer Cape, Linken's Sphere, "
        "Shiva's Guard, Monkey King Bar, Bloodthorn, Orchid, Nullifier, Heaven's Halberd, Pipe, Crimson Guard, Lotus Orb "
        "и подобные) и обычные пабные сборки героя. Ответь только JSON вида "
        '[{"n": 0, "why": "причина по-русски, до 8 слов"}], если отмечать нечего, то [].\n\n' + rows
    )
    # The first list in the answer: brackets in words after it must not break the parsing.
    found = json.JSONDecoder().raw_decode(answer, answer.index("["))[0]
    return {x["n"]: str(x["why"])[:80] for x in found if 0 <= x["n"] < len(candidates)}


def builds(report, m):
    """Adds the odd items of every player. Marks the report complete."""
    if report["parsed"]:
        shop = opendota("shop.json", "constants/items", 7)
        nominated, built = [], {}
        for i, (p, q) in enumerate(zip(report["players"], m["players"])):
            popularity = opendota(f"popularity-{p['hero_id']}.json", f"heroes/{p['hero_id']}/itemPopularity", 30)
            bought = [e["key"] for e in q.get("purchase_log") or []]
            built[i] = [shop[x]["dname"] for x in bought if (shop.get(x, {}).get("cost") or 0) >= 1800 and shop[x].get("dname")]
            found = odd_items(bought, shop, popularity)
            nominated += [(i, name, cost) for name, cost in found]
            p["odd_items"] = []
        if nominated:
            for n, why in judge(report, [(i, name) for i, name, _ in nominated], built).items():
                i, name, cost = nominated[n]
                report["players"][i]["odd_items"].append([name, cost, why])
    report["detail"] = DETAIL


def refresh(key, load):
    """Rebuilds a summary made before OpenDota had parsed the match, or by an older version of summary().

    True when nothing is left to do.
    """
    dest = DATA / (key + ".report")
    old = json.loads(dest.read_text())
    if old.get("parsed") and old.get("detail") == DETAIL:
        return True
    meta = DATA / f"{old['id']}.json"
    if meta.exists():
        m = json.loads(meta.read_text())
    else:
        m, _ = load(old["id"])
        if not m.get("version"):
            httpx.post(f"https://api.opendota.com/api/request/{old['id']}", timeout=16).raise_for_status()
            return False
        store(meta, m)
    new = summary(m, old["player"])
    # A review written before the details arrived is worth redoing.
    new["refreshed"] = old.get("refreshed", 0) if old.get("parsed") else int(time.time())
    try:
        builds(new, m)
    finally:
        if dest.exists():  # the match may have been deleted meanwhile
            store(dest, new)  # the match data is useful even if the item statistics didn't load
    if new["parsed"] and not (DATA / (key + ".txt")).exists():
        import coach  # it imports this module

        coach.parsed_now(old["id"])
    return True


def maintain(load):
    """OpenDota parses a match minutes or hours after it ends, so keep asking."""
    due = {}
    while True:
        for path in DATA.glob("*.report"):
            tries, at = due.get(path.stem, (0, 0))
            if time.time() < at:
                continue
            try:
                if refresh(path.stem, load):
                    due.pop(path.stem, None)
                    continue
            except Exception as e:
                logging.getLogger("coach").warning("Refresh failed %s", path.stem, exc_info=True)
            # Some matches are never parsed: back off up to six hours.
            due[path.stem] = (tries + 1, time.time() + min(21600, 300 * 2**tries))
            time.sleep(2)
        time.sleep(60)


def prepare(mid, player, load):
    meta = DATA / f"{mid}.json"
    if meta.exists():
        m = json.loads(meta.read_text())
    else:
        m, _ = load(mid)
        if not m.get("version") and not m.get("replay_url"):
            httpx.post(
                f"https://api.opendota.com/api/request/{mid}", timeout=16
            ).raise_for_status()
            for delay in (4, 6, 10, 15, 20):
                time.sleep(delay)
                m, _ = load(mid)
                if m.get("version") or m.get("replay_url"):
                    break
        if m.get("version"):
            store(meta, m)
    ids = [
        i
        for i, p in enumerate(m["players"])
        if player.strip().casefold()
        in (p["hero"].casefold(), (p.get("personaname") or "").casefold())
        or (player == ME and p.get("account_id") == ACCOUNT)
    ]
    if len(ids) != 1:
        raise ValueError(
            "Укажи английское имя героя: " + ", ".join(p["hero"] for p in m["players"])
        )
    idx = ids[0]
    p = m["players"][idx]
    key = f"{mid}-{idx}"
    path = DATA / (key + ".txt")
    dest = DATA / (key + ".report")
    if dest.exists() and path.exists():
        return key
    # A retry of the download must not undo what was added to the report since: the model would be paid again.
    if not (dest.exists() and json.loads(dest.read_text()).get("parsed")):
        store(dest, summary(m, idx))  # builds() is left to the background thread, an import shouldn't wait for it
    dem = DATA / f"{mid}.dem"
    if not dem.exists():
        url = m.get("replay_url")
        if not url:
            url = load(mid)[0].get("replay_url")
        download(mid, url)
    tmp = path.with_suffix(".part")
    try:
        if shutil.disk_usage(DATA).free < 1_000_000_000:
            raise ValueError("Недостаточно места для анализа")
        with tmp.open("wb") as f:
            subprocess.run(
                [
                    "/jre/bin/java",
                    "-Xmx960m",
                    "-XX:ActiveProcessorCount=2",
                    "-cp",
                    ".:lib/*",
                    "Replay",
                    str(dem),
                    str(idx),
                    p["unit"],
                    str(p["hero_id"]),
                ],
                stdout=f,
                timeout=240,
                check=True,
            )
        pack_timeline(tmp, path)
        build_scene(mid)
        # Keep the latest 20 raw downloads. Parsed timelines remain available.
        for old in sorted(
            DATA.glob("*.dem"), key=lambda f: f.stat().st_mtime, reverse=True
        )[20:]:
            old.unlink(missing_ok=True)
    finally:
        tmp.unlink(missing_ok=True)
    return key


def build_scene(mid):
    """Extract what all heroes cast and took, once per match. The map works without it, so failures only log."""
    dem, path = DATA / f"{mid}.dem", DATA / f"{mid}.scene2"
    if path.exists() or not dem.exists():
        return
    tmp = path.with_suffix(".scene-part")
    try:
        with tmp.open("wb") as f:
            subprocess.run(
                ["/jre/bin/java", "-Xmx960m", "-XX:ActiveProcessorCount=2", "-cp", ".:lib/*", "Scene", str(dem)],
                stdout=f,
                timeout=240,
                check=True,
            )
        tmp.replace(path)
        (DATA / f"{mid}.scene").unlink(missing_ok=True)  # the version without damage
    except Exception as e:
        logging.getLogger("coach").warning("Scene failed %s", mid, exc_info=True)
    finally:
        tmp.unlink(missing_ok=True)


def norm(name):
    """Entity class names and combat log names differ only in case and underscores."""
    return name.removeprefix("npc_dota_hero_").removeprefix("item_").lower().replace("_", "")


def scene(key, start, end):
    """Casts (with 15 s of lead-in for effects still running), hero states and damage of one interval."""
    mid = key.split("-")[0]
    path = DATA / (mid + ".scene2")
    if not path.exists():
        path = DATA / (mid + ".scene")  # the replay was deleted before damage was collected
    if not path.exists():
        return {}
    units = [norm(p["unit"]) for p in json.loads((DATA / (key + ".report")).read_text())["players"]]
    casts, states, hits, before, aims = [], [], [], {}, {}
    with path.open() as f:
        for line in f:
            a = line.split()
            ms = int(a[1])
            if a[0] == "S":
                row = [ms / 1000, int(a[2]), [n for i, n in FLAGS.items() if int(a[3]) & (1 << i)], int(a[4]), int(a[5])]
                if ms < start * 1000:
                    before[row[1]] = row
                elif ms <= end * 1000:
                    states.append(row)
                continue
            if a[0] == "D":
                if start * 1000 <= ms <= end * 1000 and norm(a[3]) in units:
                    attacker, victim = (x.removeprefix("npc_dota_hero_") for x in a[2:4])
                    hits.append([ms / 1000, attacker, victim, int(a[4])])
                continue
            if not (start - 15) * 1000 <= ms <= end * 1000:
                continue
            hero = norm(a[2])
            if hero not in units:
                continue
            if a[0] == "P":
                aims[hero, norm(a[3])] = [int(a[4]), int(a[5])]
            else:
                target = norm(a[4])
                casts.append(
                    [ms / 1000, units.index(hero), a[3], units.index(target) if target in units else -1,
                     aims.get((hero, norm(a[3])))]
                )
    found = dict(casts=casts, states=[*before.values(), *states])
    return dict(found, hits=hits) if path.suffix == ".scene2" else found


def job(mid, player, load):
    if not 0 < mid < 10**12 or not 1 <= len(player) <= 80:
        raise ValueError("ID или имя вне диапазона")
    with lock:
        k = (mid, player)
        if k not in jobs:
            for old in list(jobs):
                if jobs[old].done() and len(jobs) >= 4:
                    del jobs[old]
            if len(jobs) >= 4:
                raise ValueError("Очередь заполнена")
            jobs[k] = pool.submit(prepare, mid, player, load)
        task = jobs[k]
        if not task.done():
            from concurrent.futures import wait

            wait([task], timeout=0.08)
            if not task.done():
                return dict(status="processing")
        del jobs[k]
    return dict(status="ready", key=task.result())


FLAGS = {
    0: "root",
    1: "disarm",
    3: "silence",
    4: "mute",
    5: "stun",
    6: "hex",
    11: "nightmare",
    19: "command_restricted",
    48: "taunt",
}
HARD = {"stun", "hex", "nightmare", "command_restricted", "taunt"}

# Nothing to press. ponytail: a hand-kept list, the replay marks passives as activated too.
PASSIVE = set(
    "Shredder_Reactive_Armor Kaya_And_Sange Heart Bracer IronwoodBranch Gauntlets Boots "
    "PlateMail BeltOfStrength BladeOfAlacrity BootsOfElven BootsOfSpeed Broadsword ChainMail Circlet "
    "Claymore DemonEdge Devastator DragonLance Eaglehorn EchoSabre GlovesOfHaste GreaterCritical "
    "LesserCritical Maelstrom MithrilHammer OblivionStaff OgreAxe Orb_Of_Corrosion PointBooster Reaver "
    "Ring_Of_Basilius RingOfHealth Sange SangeAndYasha Yasha Kaya Slippers SobiMask StaffOfWizardry "
    "UltimateScepter Vanguard VoidStone WindLace WizardHat WraithBand Perseverance CraniumBasher "
    "Desolator Buckler Blight_Stone AeonDisk Witch_Blade Fluffy_Hat SpecialistsArray".split()
)


def frame(a, idx):
    ms, state, hp, mana, life = map(int, a[1:6])
    flags = [n for i, n in FLAGS.items() if state & (1 << i)]
    if life or hp <= 0:
        flags = ["dead"]
    units = []
    for q in a[6:16]:
        if q == "-":
            continue
        name, x, y, side, r, d, dead = q.split(",")
        units.append([name, *map(int, (x, y, side, r, d, dead))])
    if len(units) != 10:
        return None
    h = units[idx]
    blocked = bool(set(flags) & HARD or "dead" in flags)
    buttons = {}
    for b in a[16:]:
        i, name, cd, cost, lvl, active = b.split(",")
        if name in PASSIVE or name.startswith("Recipe_"):
            continue
        if int(lvl) == 0 or active == "0":
            continue
        item = int(i) >= 7
        reason = (
            "blocked"
            if blocked
            else "mute"
            if item and "mute" in flags
            else "silence"
            if not item and "silence" in flags
            else "root"
            if "root" in flags and ("TimberChain" in name or "BlinkDagger" in name)
            else "cd"
            if int(cd) > 0
            else "mana"
            if int(cost) > mana
            else "possible"
        )
        buttons[name] = [reason, int(cd) / 1000, int(cost)]
    return dict(
        t=ms / 1000,
        hp=hp,
        mana=mana,
        flags=flags,
        buttons=buttons,
        units=units,
        seen_by_enemy=h[4 if h[3] == 3 else 5],
    )


def window(key, start, end):
    if not re.fullmatch(r"\d{1,12}-[0-9]", key) or not 0 <= start < end <= start + 60:
        raise ValueError("Нужен интервал до 60 секунд")
    idx = int(key.split("-")[1])
    rows = []
    events = []
    orders = []
    with open_timeline(DATA / (key + ".txt")) as f:
        for line in f:
            ms = int(line.split(" ", 2)[1])
            if not start * 1000 <= ms <= end * 1000:
                continue
            a = line.split()
            if a[0] == "T":
                fr = frame(a, idx)
                if fr:
                    rows.append(fr)
            elif a[0] == "E":
                events.append(
                    [
                        ms / 1000,
                        a[2],
                        a[3].removeprefix("npc_dota_hero_"),
                        a[4].removeprefix("npc_dota_hero_"),
                        a[5],
                        int(a[6]),
                    ]
                )
            elif a[0] == "O":
                orders.append(
                    [
                        ms / 1000,
                        a[2].removeprefix("DOTA_UNIT_ORDER_"),
                        a[3].removeprefix("CDOTA_"),
                        *map(int, a[4:7]),
                        a[7] == "true",
                    ]
                )
    if not rows:
        raise ValueError("Нет кадров для этого интервала")
    w = dict(frames=rows, events=events, orders=orders)
    return dict(**w, **breakdown(w, idx), **scene(key, start, end))


def breakdown(w, idx):
    # Combine adjacent observations of the same kind. Don't count frames as physical keypresses.
    from bisect import bisect_right

    rows = w["frames"]
    times = [q["t"] for q in rows]
    groups = {}
    for t, kind, name, *rest in w["orders"]:
        if not kind.startswith("CAST"):
            continue
        pos = bisect_right(times, t) - 1
        if pos < 0:
            continue
        r = rows[pos]
        button = name.removeprefix("Item_").removeprefix("Ability_")
        b = r["buttons"].get(button)
        if b is None or b[0] in ("possible", "dead") or "dead" in r["flags"]:
            continue
        status = b[0]
        if status == "blocked":
            status = next((x for x in r["flags"] if x in HARD), status)
        k = (button, status)
        if k not in groups:
            groups[k] = dict(first=t, last=t, button=button, status=status, count=0)
        groups[k]["count"] += 1
        groups[k]["last"] = t
    deaths = []
    for i, r in enumerate(rows):
        if not i or "dead" not in r["flags"] or "dead" in rows[i - 1]["flags"]:
            continue
        j = i - 1
        while j >= 0 and set(rows[j]["flags"]) & HARD:
            j -= 1
        duration = round(r["t"] - rows[j + 1]["t"], 3)
        info = dict(t=r["t"], hard_control_seconds=duration, truncated=j < 0)
        if j >= 0:
            s = rows[j]
            h = s["units"][idx]
            info["last_free_sample"] = s["t"]
            info["flags"] = s["flags"]
            info["possible"] = [
                n for n, b in s["buttons"].items() if b[0] == "possible"
            ]
            info["allies_600"] = [
                q[0]
                for q in s["units"]
                if q != h
                and not q[6]
                and q[3] == h[3]
                and math.dist(q[1:3], h[1:3]) <= 600
            ]
            info["visible_enemies_1200"] = [
                q[0]
                for q in s["units"]
                if not q[6]
                and q[3] != h[3]
                and q[h[3] + 2] == 1
                and math.dist(q[1:3], h[1:3]) <= 1200
            ]
        deaths.append(info)
    return dict(blocked_orders=list(groups.values()), death_windows=deaths)


def compact(w, idx):
    rows = w["frames"]
    states = []
    vision = []
    positions = []
    attempts = []
    for r in rows:
        t = r["t"]
        if not states or states[-1][1] != r["flags"]:
            states.append([t, r["flags"]])
        h = r["units"][idx]
        seen = [
            q[0] for q in r["units"] if q[3] != h[3] and q[h[3] + 2] == 1 and not q[6]
        ]
        if not vision or vision[-1][1:] != [seen, r["seen_by_enemy"]]:
            vision.append([t, seen, r["seen_by_enemy"]])
        if not positions or t - positions[-1][0] >= 0.97:
            positions.append(
                [
                    t,
                    h[1],
                    h[2],
                    r["hp"],
                    {
                        q[0]: round(math.dist(q[1:3], h[1:3]))
                        for q in r["units"]
                        if q is not h and not q[6]
                    },
                ]
            )
    for t, kind, name, *_ in w["orders"]:
        if not kind.startswith("CAST"):
            continue
        r = min(rows, key=lambda a: abs(a["t"] - t))
        b = name.removeprefix("Item_").removeprefix("Ability_")
        attempts.append([t, b, r["flags"], r["buttons"].get(b)])
    return dict(
        **breakdown(w, idx),
        control_changes=states,
        vision_changes=vision,
        cast_orders=attempts,
        positions=positions,
        events=[
            e
            for e in w["events"]
            if e[1] != "DAMAGE"
            and (
                not e[1].startswith("MODIFIER")
                or re.search(
                    "black_hole|stun|silence|seal|call|hex|root|leash|cyclone|malefice|sleep|duel|taunt|fear|mute"
                "|skewer|knockback|horn_toss|_pull|meat_hook|flaming_lasso|vacuum|forcestaff|hurricane_pike|tiny_toss",
                    e[4],
                )
            )
        ],
        buttons_at_start=rows[0]["buttons"],
        notes="Seconds. Vision [time, visible enemies, seen by opponents 1/0/-1 unknown]. Positions [time,x,y,hp,distances] include hidden units. Orders are attempts, not executions. Buttons [preliminary status, cooldown seconds, mana cost]. Possible does not verify range, targets, charges, trees, cast animation or latency.",
    )


def install(server, load):
    @server.tool()
    def replay_window(
        match_id: int, start: float, end: float, player: str = ME
    ) -> dict:
        """Download and inspect a real Valve replay, game seconds, up to 60s. Retry after 5s if processing. Check cast orders, status flags, cooldown, visibility and positions before attributing errors. Use a short window for precision."""
        result = job(match_id, player, load)
        if result["status"] != "ready":
            return result
        key = result["key"]
        return dict(**result, **compact(window(key, start, end), int(key[-1])))

    @server.tool()
    def turning_points(match_id: int, player: str = ME) -> dict:
        """Biggest 2 minute net worth swings, deaths before buildings, fast deaths after buyback. Correlations only. Also schedules replay import."""
        result = job(match_id, player, load)
        if "key" not in result:
            return result
        data = json.loads((DATA / (result["key"] + ".report")).read_text())
        return dict(
            **result,
            swings=data["swings"],
            team=[q for q in data["players"] if q["ally"]],
        )


def api(path, params):
    if path == "library":
        out = []
        def age(f):
            try:
                return f.stat().st_mtime
            except OSError:
                return 0

        for file in sorted(DATA.glob("*.report"), key=age, reverse=True):
            if not listed(file.stem):
                continue
            try:
                d = json.loads(file.read_text())
            except (OSError, ValueError):  # deleted while the list was being built
                continue
            me = d["players"][d["player"]]
            added = file.with_suffix(".added")
            out.append(
                dict(
                    key=file.stem,
                    kills=me["kills"],
                    deaths=me["deaths"],
                    assists=me["assists"],
                    unit=d["players"][d["player"]]["unit"],
                    reviewed=file.with_suffix(".ai").exists() and json.loads(file.with_suffix(".ai").read_text()).get("state")=="ready",
                    id=d["id"],
                    start=d["start"],
                    hero=d["players"][d["player"]]["hero"],
                    won=d["won"],
                    ready=file.with_suffix(".txt").exists(),
                    other=not own(file.stem) and added.read_text() != ME,
                )
            )
        return out
    key = params["key"]
    if not re.fullmatch(r"\d{1,12}-[0-9]", key):
        raise ValueError("ID")
    if path == "report":
        return json.loads((DATA / (key + ".report")).read_text())
    if path == "window":
        # The report is there minutes before the replay is downloaded and read: the page waits.
        if not (DATA / (key + ".txt")).exists():
            import coach  # it imports this module

            if coach.pending.get(key.split("-")[0], {}).get("done") == "summary":
                raise ValueError("Повтора по этой катке нет: Valve его не отдала")
            return dict(pending=True)
        return window(key, float(params["start"]), float(params["end"]))
    raise ValueError("Unknown request")


def routes(app, load):
    # Matches imported before the scene file existed. Same single worker as imports, so one Java at a time.
    for dem in DATA.glob("*.dem"):
        pool.submit(build_scene, dem.stem)
    pool.submit(pack_old_timelines)
    threading.Thread(target=maintain, args=(load,), daemon=True).start()

    async def index(req):
        return FileResponse(
            WEB / "index.html",
            headers={"Cache-Control": "no-cache", "Referrer-Policy": "no-referrer"},
        )

    app.router.routes.append(Mount("/_next", StaticFiles(directory=WEB / "_next")))

    async def handle(req):
        try:
            path = req.path_params["path"]
            p = req.query_params
            if path == "import":
                if req.method != "POST" or req.headers.get("x-coach") != "1":
                    return JSONResponse({}, 403)
                player = p.get("player") or ME
                data = await run_in_threadpool(job, int(p["id"]), player, load)
                if "key" in data:
                    (DATA / (data["key"] + ".added")).write_text(player)
            else:
                data = await run_in_threadpool(api, path, p)
            return JSONResponse(data, headers={"Cache-Control": "no-store"})
        except Exception as e:
            return JSONResponse({"error": str(e)[:320]}, 400)

    app.router.routes.extend(
        [Route("/", index), Route("/api/{path}", handle, methods=["GET", "POST"])]
    )
