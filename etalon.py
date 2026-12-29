"""Reference numbers and a win chance model out of recently parsed public matches. Run by hand after a patch:

python3 etalon.py collect /tmp/matches 1500
python3 etalon.py build /tmp/matches etalon.json
"""

import json
import math
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.opendota.com/api/"
# The coach itself asks OpenDota from the same address: leave it this much of the day's quota.
RESERVE = 900
MINUTES = (5, 10, 15, 20)
METRICS = ("lh", "dn", "gold", "xp")
ITEMS = ("boots", "bottle", "power_treads", "travel_boots", "blink", "black_king_bar", "kaya", "yasha_and_kaya",
         "force_staff", "cyclone", "aeon_disk", "bfury", "maelstrom", "manta", "ultimate_scepter")


def get(path):
    """(data, requests left today). One request a second keeps under the minute limit."""
    request = urllib.request.Request(API + path, headers={"User-Agent": "dota-reference/1"})
    for wait in (1.1, 30, 60, 60):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(request, timeout=90) as answer:
                return json.load(answer), int(answer.headers.get("x-rate-limit-remaining-day") or RESERVE + 1)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
    raise urllib.error.URLError("OpenDota keeps refusing: the quota is spent")


def slim(m):
    """Only numbers: no names and no account ids are kept."""
    if m.get("game_mode") == 23 or (m.get("duration") or 0) < 900 or not m.get("radiant_gold_adv"):
        return None
    players = [
        dict(
            hero=p["hero_id"], radiant=p["isRadiant"], role=p.get("lane_role"), rank=p.get("rank_tier"),
            **{k: p[k + "_t"] for k in METRICS},
            buys={e["key"]: e["time"] for e in reversed(p.get("purchase_log") or []) if e["key"] in ITEMS},
        )
        for p in m.get("players") or [] if p.get("lh_t") and p.get("gold_t")
    ]
    if len(players) != 10:
        return None
    return dict(
        id=m["match_id"], win=bool(m["radiant_win"]), patch=m.get("patch"),
        gold=m["radiant_gold_adv"], xp=m["radiant_xp_adv"],
        buildings=[[e["time"], e["key"]] for e in m.get("objectives") or [] if e.get("type") == "building_kill"],
        aegis=[[e["time"], e.get("slot", 0) < 5] for e in m.get("objectives") or [] if e.get("type") == "CHAT_MESSAGE_AEGIS"],
        players=players,
    )


def collect(folder, wanted):
    folder.mkdir(parents=True, exist_ok=True)
    before, asked = "", 0
    while asked < wanted:
        page, left = get("parsedMatches" + before)
        if not page or left <= RESERVE:
            break
        before = f"?less_than_match_id={page[-1]['match_id']}"
        for row in page:
            path = folder / f"{row['match_id']}.json"
            if path.exists():
                continue
            try:
                match, left = get(f"matches/{row['match_id']}")
            except (urllib.error.URLError, OSError, ValueError) as e:
                print("skipped", row["match_id"], e, flush=True)
                time.sleep(10)
                continue
            asked += 1
            path.write_text(json.dumps(slim(match), separators=(",", ":")))
            if asked % 100 == 0:
                print(asked, "asked,", left, "left today", flush=True)
            if asked >= wanted or left <= RESERVE:
                return


def features(m, minute):
    """What a minute of a match looks like from the radiant side."""
    second = minute * 60
    towers = sum((1 if "badguys" in k else -1) for t, k in m["buildings"] if t <= second and "tower" in k)
    rax = sum((1 if "badguys" in k else -1) for t, k in m["buildings"] if t <= second and "rax" in k)
    aegis = next((1 if ours else -1 for t, ours in reversed(m["aegis"]) if t <= second < t + 300), 0)
    gold, xp = m["gold"][minute] / 1000, m["xp"][minute] / 1000
    # A lead is worth less the longer the game has run. Before minute ten it is a few hundred gold: no bigger weight.
    early = 20 / (10 + max(minute, 10))
    # The constant is the side of the map: at an even game radiant has been winning more often than not.
    return [1.0, gold * early, gold * early * early, xp * early, xp * early * early, towers / 3, rax / 2, aegis]


def chance(weights, x):
    z = sum(w * v for w, v in zip(weights, x))
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def solve(a, b):
    n = len(b)
    a = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(n):
            if r != col and a[col][col]:
                factor = a[r][col] / a[col][col]
                a[r] = [v - factor * w for v, w in zip(a[r], a[col])]
    return [a[i][n] / a[i][i] if a[i][i] else 0.0 for i in range(n)]


def fit(rows, steps=8, ridge=1.0):
    """Logistic regression by Newton's method: a handful of features needs no library."""
    n = len(rows[0][0])
    weights = [0.0] * n
    for _ in range(steps):
        gradient = [-ridge * w for w in weights]
        hessian = [[ridge if i == j else 0.0 for j in range(n)] for i in range(n)]
        for x, y in rows:
            p = chance(weights, x)
            spread = p * (1 - p)
            for i in range(n):
                gradient[i] += (y - p) * x[i]
                for j in range(i, n):
                    hessian[i][j] += spread * x[i] * x[j]
        for i in range(n):
            for j in range(i):
                hessian[i][j] = hessian[j][i]
        weights = [w + d for w, d in zip(weights, solve(hessian, gradient))]
    return weights


def position(m, p):
    team = sorted((q for q in m["players"] if q["radiant"] == p["radiant"]),
                  key=lambda q: -q["gold"][min(10, len(q["gold"]) - 1)])
    if p not in team[:3]:
        return "support"
    return "mid" if p["role"] == 2 else "core"


# Professional matches come with per-minute arrays in OpenDota's own database: one query gives every hero at once.
SINCE = "m.start_time > extract(epoch from now()) - 5184000"
PLAYERS = f"""WITH r AS (SELECT pm.hero_id, CASE WHEN rank() OVER
 (PARTITION BY pm.match_id, pm.player_slot < 128 ORDER BY pm.gold_t[11] DESC) > 3 THEN 'support'
 WHEN pm.lane_role = 2 THEN 'mid' ELSE 'core' END AS pos, pm.lh_t, pm.dn_t, pm.gold_t, pm.xp_t
 FROM player_matches pm JOIN matches m USING (match_id) WHERE {SINCE} AND pm.lh_t IS NOT NULL)"""
# The arrays of the database start at 1: minute ten is the eleventh number.
MEDIANS = ", ".join(
    f"percentile_cont(0.5) WITHIN GROUP (ORDER BY {metric}_t[{minute + 1}]) AS {metric}{minute}"
    for minute in MINUTES for metric in METRICS
)
BOUGHT = f"""WITH b AS (SELECT pm.hero_id, pm.match_id, p->>'key' AS item, min((p->>'time')::int) AS t
 FROM player_matches pm JOIN matches m USING (match_id), unnest(pm.purchase_log) AS p
 WHERE {SINCE} AND p->>'key' IN ({", ".join(f"'{item}'" for item in ITEMS)}) GROUP BY pm.hero_id, pm.match_id, p->>'key')
 SELECT hero_id, item, count(*) AS n, percentile_cont(0.5) WITHIN GROUP (ORDER BY t) AS t FROM b
 GROUP BY hero_id, item HAVING count(*) >= 5"""


def professionals():
    def rows(sql):
        data, _ = get("explorer?" + urllib.parse.urlencode({"sql": " ".join(sql.split())}))
        if data.get("err"):
            raise SystemExit("OpenDota: " + data["err"])
        return data["rows"]

    def cell(row):
        return {str(t): {k: round(row[f"{k}{t}"]) for k in METRICS if row[f"{k}{t}"] is not None} for t in MINUTES}

    heroes = {
        f"{r['hero_id']}:{r['pos']}": dict(n=r["n"], **cell(r))
        for r in rows(f"{PLAYERS} SELECT hero_id, pos, count(*) AS n, {MEDIANS} FROM r GROUP BY hero_id, pos HAVING count(*) >= 10")
    }
    positions = {r["pos"]: dict(n=r["n"], **cell(r)) for r in rows(f"{PLAYERS} SELECT pos, count(*) AS n, {MEDIANS} FROM r GROUP BY pos")}
    items = {}
    for r in rows(BOUGHT):
        items.setdefault(str(r["hero_id"]), {})[r["item"]] = [round(r["t"]), r["n"]]
    return dict(heroes=heroes, positions=positions, items=items)


def quantile(values, q):
    values = sorted(values)
    at = q * (len(values) - 1)
    low = int(at)
    return round(values[low] + (values[min(low + 1, len(values) - 1)] - values[low]) * (at - low))


def build(folder, out):
    matches = [m for m in (json.loads(f.read_text()) for f in sorted(folder.glob("*.json"))) if m]
    rows = lambda group: [(features(m, t), int(m["win"])) for m in group for t in range(1, len(m["gold"]))]
    held = [m for m in matches if m["id"] % 5 == 0]
    weights = fit(rows([m for m in matches if m["id"] % 5]))
    check = {}
    for minute in (10, 20, 30, 40):
        seen = [(chance(weights, features(m, minute)), m["win"]) for m in held if len(m["gold"]) > minute]
        if seen:
            check[str(minute)] = dict(
                matches=len(seen), right=round(sum((p > 0.5) == w for p, w in seen) / len(seen), 3),
                loss=round(-sum(math.log(p if w else 1 - p) for p, w in seen) / len(seen), 3),
            )
    cells, buys = {}, {}
    for m in matches:
        for p in m["players"]:
            key = f"{p['hero']}:{position(m, p)}"
            for minute in MINUTES:
                if minute < len(p["lh"]):
                    for metric in METRICS:
                        cells.setdefault(key, {}).setdefault(minute, {}).setdefault(metric, []).append(p[metric][minute])
            if m["win"] == p["radiant"]:
                for item, second in p["buys"].items():
                    buys.setdefault(key, {}).setdefault(item, []).append(second)
    heroes = {
        key: {str(t): {"n": len(v["lh"]), **{k: [quantile(v[k], 0.5), quantile(v[k], 0.75)] for k in METRICS}}
              for t, v in found.items() if len(v["lh"]) >= 15}
        for key, found in cells.items()
    }
    # An item is worth naming when at least a fifth of the winners bought it.
    for key, found in buys.items():
        games = len(cells.get(key, {}).get(5, {}).get("lh", []))
        common = {item: quantile(v, 0.5) for item, v in found.items() if len(v) >= max(8, games / 10)}
        if common and key in heroes:
            heroes[key]["items"] = common
    data = dict(
        built=time.strftime("%Y-%m-%d"), matches=len(matches), patch=max((m["patch"] or 0 for m in matches), default=0),
        weights=[round(w, 4) for w in weights], check=check, heroes={k: v for k, v in heroes.items() if v},
        pro=professionals(),
    )
    out.write_text(json.dumps(data, separators=(",", ":")))
    print(json.dumps(dict(matches=len(matches), held=len(held), check=check, weights=data["weights"], cells=len(data["heroes"]))))


if __name__ == "__main__":
    command, folder = sys.argv[1], Path(sys.argv[2])
    collect(folder, int(sys.argv[3])) if command == "collect" else build(folder, Path(sys.argv[3]))
