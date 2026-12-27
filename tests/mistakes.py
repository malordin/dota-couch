"""Synthetic unit tests for all 8 mistake detectors, excuses, tag merging, ranking, building attribution and API.

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/mistakes.py
"""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from starlette.applications import Starlette

import coach
import dota
import habits
import mistakes
import replay


def t_line(sec, units, buttons=(), state=0, hp=1000, mana=500, life=0):
    u_str = " ".join(f"{n},{x},{y},{s},{vr},{vd},{d}" for n, x, y, s, vr, vd, d in units)
    b_str = " ".join(f"{slot},{name},{cd},{cost},{lvl},{act}" for slot, name, cd, cost, lvl, act in buttons)
    return f"T {sec * 1000} {state} {hp} {mana} {life} {u_str}" + (f" {b_str}" if b_str else "")


def base_units(overrides=None):
    # Slots 0..4 Radiant (side 2) near (0,0); slots 5..9 Dire (side 3) far at (9000,9000), visible=1, alive=0.
    u = [[f"Hero{i}", 0 if i < 5 else 9000, 0 if i < 5 else 9000, 2 if i < 5 else 3, 1, 1, 0] for i in range(10)]
    for i, vals in (overrides or {}).items():
        for k, v in vals.items():
            u[i][k] = v
    return u


def fake_tf(start, end, my_d=2, en_d=0, my_gold=-1500, overrides=None):
    players = []
    for i in range(10):
        row = {
            "gold_delta": my_gold if i == 0 else 0,
            "damage": 1000 if i in (1, 2, 5, 6) else 0,
            "healing": 0,
            "deaths": 1 if (i in (1, 2) and my_d >= 2) or (i == 1 and my_d == 1) else (1 if i == 5 and en_d >= 1 else 0),
            "buybacks": 0,
            "ability_uses": {},
            "item_uses": {},
        }
        if overrides and i in overrides:
            row.update(overrides[i])
        players.append(row)
    return {"start": start, "end": end, "players": players}


async def main():
    orig_data = replay.DATA
    orig_mdata = mistakes.DATA
    orig_cdata = coach.DATA
    orig_hfile = habits.FILE
    orig_ab = dota.abilities
    orig_it = dota.items

    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        replay.DATA = mistakes.DATA = coach.DATA = td
        habits.FILE = td / "habits.json"
        dota.abilities = lambda: {
            "luna_eclipse": {"cd": 105, "dname": "Eclipse", "behavior": "No Target"},
            "pa_coup": {"cd": 60, "dname": "Coup", "behavior": "Passive"},
        }
        dota.items = lambda: {}

        try:
            # 1. Unavailable checks: no .txt and unparsed report.
            k_no_txt = "1001-0"
            (td / f"{k_no_txt}.report").write_text(json.dumps({"id": 1001, "player": 0, "parsed": True, "players": []}))
            r_no_txt = mistakes.compute(k_no_txt)
            assert r_no_txt["available"] is False and "повтора" in r_no_txt["reason"]

            k_unparsed = "1002-0"
            (td / f"{k_unparsed}.report").write_text(json.dumps({"id": 1002, "player": 0, "parsed": False, "players": []}))
            (td / f"{k_unparsed}.txt").write_text("")
            r_unparsed = mistakes.compute(k_unparsed)
            assert r_unparsed["available"] is False and "OpenDota" in r_unparsed["reason"]

            # 2. Comprehensive synthetic match covering all 8 detectors + negative excuses + merging + no double buildings.
            key = "2001-0"
            lines = []

            # t=300: CLEAN death (1 enemy visible, ally nearby, BKB on CD, passive ult -> NO mistake).
            for s in range(292, 301):
                u = base_units({0: {1: 1000, 2: 1000}, 1: {1: 1200, 2: 1000}, 5: {1: 1300, 2: 1000, 4: 1}})
                lines.append(t_line(s, u, buttons=[(5, "PA_Coup", 0, 0, 1, 1), (7, "Black_King_Bar", 5000, 0, 1, 1)]))

            # t=500: EXCUSE death (global killer at dist=12000, vis=0, 0 enemies nearby, BKB ready + Eclipse ready -> NO save, NO ult, NO blind).
            for s in range(492, 501):
                u = base_units({0: {1: 0, 2: 0}, 1: {1: 5000, 2: 0}, 5: {1: 12000, 2: 0, 4: 0}})
                lines.append(t_line(s, u, buttons=[(5, "Luna_Eclipse", 0, 150, 1, 1), (7, "Black_King_Bar", 0, 0, 1, 1)]))

            # t=700: EXCUSE for ult (only 1 enemy nearby, outside teamfight; BKB not owned; killer visible) -> NO mistake.
            for s in range(692, 701):
                u = base_units({0: {1: 2000, 2: 2000}, 1: {1: 2200, 2: 2000}, 5: {1: 2300, 2: 2000, 4: 1}})
                lines.append(t_line(s, u, buttons=[(5, "Luna_Eclipse", 0, 150, 1, 1)]))

            # t=900: EXCUSE for blind (non-hero killer "Tower", alone, 0 enemies nearby) -> NO mistake.
            for s in range(892, 901):
                u = base_units({0: {1: 3000, 2: 3000}, 1: {1: 8000, 2: 8000}})
                lines.append(t_line(s, u))

            # t=1100 and t=1150: SAME teamfight (1090..1160) -> 1150 must NOT trigger `again`.
            # Also at 1100, teammate slot 1 died at 1096 right next to player -> eff_allies = 1, enemies = 2 -> NOT `outnumbered`.
            for s in range(1092, 1152):
                u = base_units({
                    0: {1: 4000, 2: 4000},
                    1: {1: 4100, 2: 4000, 6: 1 if 1096 <= s < 1135 else 0},
                    5: {1: 4200, 2: 4000, 4: 1},
                    6: {1: 4300, 2: 4000, 4: 1},
                })
                lines.append(t_line(s, u))

            # t=1300: MERGED mistake (`save` + `ult` + `outnumbered` + `blind`):
            # Alone vs 2 enemies, killer Hero5 unseen at t-5 (dist 1000), BKB + Eclipse ready!
            for s in range(1292, 1301):
                u = base_units({
                    0: {1: 1000, 2: 5000},
                    1: {1: 8000, 2: 0},
                    2: {1: 8000, 2: 0},
                    3: {1: 8000, 2: 0},
                    4: {1: 8000, 2: 0},
                    5: {1: 1800, 2: 5000, 4: 0 if s <= 1296 else 1},
                    6: {1: 1700, 2: 5000, 4: 1},
                })
                lines.append(t_line(s, u, buttons=[(5, "Luna_Eclipse", 0, 150, 1, 1), (7, "Black_King_Bar", 0, 0, 1, 1)]))

            # t=1360: `again` (60s after 1300, NOT in same teamfight). Own tower2 falls at 1350 ->
            # falls in [1300, 1360] (1300's +60s window) AND NOT in [1360, 1420];
            # Own tower3 falls at 1375 -> falls in BOTH 1300..1360? No, 1375 > 1360.
            # Test double-counting explicitly with t=1300 and t=1340! Let's put `again` at t=1340 so tower2 at 1355 is inside BOTH 1300..1360 AND 1340..1400!
            for s in range(1332, 1341):
                u = base_units({0: {1: 1000, 2: 5000}, 1: {1: 1100, 2: 5000}, 5: {1: 1200, 2: 5000, 4: 1}})
                lines.append(t_line(s, u))

            # TF 800..830 (13:20): CORE early-game `miss` EXCUSE (core before 20:00 must NOT be reported!).
            for s in range(795, 832):
                u = base_units({
                    0: {1: -5000, 2: -5000},
                    1: {1: 5000, 2: 5000},
                    2: {1: 5100, 2: 5000},
                    5: {1: 5200, 2: 5000},
                    6: {1: 5300, 2: 5000},
                })
                lines.append(t_line(s, u))

            # TF 1500..1530 (25:00): `miss` (core >= 20:00, team lost 0:2, player alive at (-5000,-5000), fight at (5000,5000), TravelBoots ready!).
            for s in range(1495, 1532):
                u = base_units({
                    0: {1: -5000, 2: -5000},
                    1: {1: 5000, 2: 5000},
                    2: {1: 5100, 2: 5000},
                    5: {1: 5200, 2: 5000},
                    6: {1: 5300, 2: 5000},
                })
                lines.append(t_line(s, u, buttons=[(7, "TravelBoots", 0, 0, 1, 1)]))

            # TF 1600..1630: `miss` EXCUSE (split push: our team took enemy tower at 1620 -> NOT `miss`!).
            for s in range(1595, 1632):
                u = base_units({
                    0: {1: -5000, 2: -5000},
                    1: {1: 5000, 2: 5000},
                    2: {1: 5100, 2: 5000},
                    5: {1: 5200, 2: 5000},
                    6: {1: 5300, 2: 5000},
                })
                lines.append(t_line(s, u))

            # TF 1700..1730: `idle_ult` (team lost 0:2, player participated dmg=1200 and survived, Eclipse ready entire fight, never cast).
            for s in range(1695, 1732):
                u = base_units({
                    0: {1: 5000, 2: 5000},
                    1: {1: 5100, 2: 5000},
                    2: {1: 5200, 2: 5000},
                    5: {1: 5300, 2: 5000},
                    6: {1: 5400, 2: 5000},
                })
                lines.append(t_line(s, u, buttons=[(5, "Luna_Eclipse", 0, 150, 1, 1)]))

            # TF 1800..1830: `idle_ult` EXCUSE (player cast Eclipse during fight -> NOT `idle_ult`).
            for s in range(1795, 1832):
                u = base_units({
                    0: {1: 5000, 2: 5000},
                    1: {1: 5100, 2: 5000},
                    2: {1: 5200, 2: 5000},
                    5: {1: 5300, 2: 5000},
                    6: {1: 5400, 2: 5000},
                })
                cd = 0 if s < 1805 else 90000
                lines.append(t_line(s, u, buttons=[(5, "Luna_Eclipse", cd, 150, 1, 1)]))

            (td / f"{key}.txt").write_text("\n".join(lines) + "\n")

            # Slot 0 is a core (top 3 net_worth on team); slots 3 and 4 are supports (bottom 2).
            nws = [18000, 15000, 12000, 7000, 5000, 18000, 15000, 12000, 7000, 5000]
            players = [{"hero": f"Hero{i}", "dead": [], "hero_healing": 0, "net_worth": nws[i]} for i in range(10)]
            players[0]["dead"] = [
                [300, "Hero5"],
                [500, "Hero5"],
                [700, "Hero5"],
                [900, "Tower"],
                [1100, "Hero5"],
                [1150, "Hero5"],
                [1300, "Hero5"],
                [1340, "Hero5"],
            ]
            players[0]["odd_items"] = [["Dagon", 2850, "не подходит керри"]]
            players[1]["dead"] = [[1096, "Hero5"]]
            lead_arr = [0] * 35
            lead_arr[22] = -9300
            lead_arr[23] = -11600
            report = {
                "id": 2001,
                "player": 0,
                "won": False,
                "duration": 2000,
                "parsed": True,
                "score": [10, 25],
                "lead": lead_arr,
                "swings": [],
                "players": players,
            }
            (td / f"{key}.report").write_text(json.dumps(report))

            match_meta = {
                "radiant_win": False,
                "duration": 2000,
                "players": [{"gold_t": [], "purchase_log": [], "buyback_log": []} for _ in range(10)],
                "teamfights": [
                    fake_tf(800, 830, my_d=2, en_d=0, my_gold=-1500, overrides={0: {"deaths": 0, "damage": 0, "healing": 0}}),
                    fake_tf(1090, 1160, my_d=2, en_d=1, overrides={0: {"deaths": 2, "damage": 500}}),
                    fake_tf(1500, 1530, my_d=2, en_d=0, my_gold=-2200, overrides={0: {"deaths": 0, "damage": 0, "healing": 0}}),
                    fake_tf(1600, 1630, my_d=2, en_d=0, my_gold=-1500, overrides={0: {"deaths": 0, "damage": 0, "healing": 0}}),
                    fake_tf(1700, 1730, my_d=2, en_d=0, my_gold=-3500, overrides={0: {"deaths": 0, "damage": 1200}}),
                    fake_tf(1800, 1830, my_d=2, en_d=0, my_gold=-2000, overrides={0: {"deaths": 0, "damage": 1200, "ability_uses": {"luna_eclipse": 1}}}),
                ],
                "objectives": [
                    # Shared window with both 1300 and 1340: must be attributed ONLY to 1340 (latest), never double-counted!
                    {"type": "building_kill", "time": 1355, "key": "npc_dota_goodguys_tower3_mid"},
                    # Enemy tower during TF 1600..1630 -> split-push excuse!
                    {"type": "building_kill", "time": 1620, "key": "npc_dota_badguys_tower2_bot"},
                    # Enemy Roshan right after TF 1700..1730 -> boosts idle_ult cost!
                    {"type": "CHAT_MESSAGE_ROSHAN_KILL", "time": 1750, "team": 3},
                ],
            }
            (td / "2001.json").write_text(json.dumps(match_meta))

            # Seed habits file to test `repeated` flag.
            habits.FILE.write_text(
                json.dumps(
                    {
                        "games": 5,
                        "list": [
                            {"id": "outnumbered", "title": "Ловят в меньшинстве", "stat": "s", "remind": "r"},
                            {"id": "save:Black_King_Bar", "title": "BKB", "stat": "s", "remind": "r"},
                            {"id": "save:ForceStaff", "title": "Force", "stat": "s", "remind": "r"},
                        ],
                    }
                )
            )

            res = mistakes.compute(key)
            assert res["available"] is True, res
            by_t = {it["t"]: it for it in res["items"]}

            # Excused moments must NOT be listed (including core miss at 800 < 20:00).
            for clean_t in (300, 500, 700, 800, 900, 1100, 1150, 1600, 1800):
                assert clean_t not in by_t, f"excused moment {clean_t} leaked: {by_t.get(clean_t)}"

            # Exact 4 expected timed mistakes: 1300 (merged), 1340 (again), 1500 (miss), 1700 (idle_ult).
            assert set(by_t.keys()) == {1300, 1340, 1500, 1700}, set(by_t.keys())
            assert set(by_t[1300]["tags"]) == {"save", "ult", "outnumbered", "blind"}, by_t[1300]["tags"]
            assert not any("1600" in f for f in by_t[1300]["facts"]), by_t[1300]["facts"]
            assert sum(1 for tip in by_t[1300]["fix"] if "тёмную зону" in tip or "без команды" in tip) == 1, by_t[1300]["fix"]
            assert by_t[1340]["tags"] == ["again"], by_t[1340]["tags"]
            assert any("лид -9.3к → -11.6к" in c for c in by_t[1340]["cost"]), by_t[1340]["cost"]
            assert by_t[1500]["tags"] == ["miss"], by_t[1500]["tags"]
            assert any("ТП был готов" in f for f in by_t[1500]["facts"]), by_t[1500]["facts"]
            assert any("тыс." in f for f in by_t[1500]["facts"]), by_t[1500]["facts"]
            assert any("-2\u00a0200 золота в драке" in c for c in by_t[1500]["cost"]), by_t[1500]["cost"]
            assert by_t[1700]["tags"] == ["idle_ult"], by_t[1700]["tags"]
            assert any("-3\u00a0500 золота в драке" in c for c in by_t[1700]["cost"]), by_t[1700]["cost"]

            # 3. Support miss cutoff: < 10:00 skipped, >= 10:00 reported.
            k_sup = "2002-4"
            sup_lines = []
            for base_t in (400, 700):
                for s in range(base_t - 5, base_t + 32):
                    u = base_units({
                        4: {1: -5000, 2: -5000},
                        0: {1: 5000, 2: 5000},
                        1: {1: 5100, 2: 5000},
                        5: {1: 5200, 2: 5000},
                        6: {1: 5300, 2: 5000},
                    })
                    sup_lines.append(t_line(s, u))
            (td / f"{k_sup}.txt").write_text("\n".join(sup_lines) + "\n")
            sup_rep = {
                "id": 2002,
                "player": 4,
                "won": False,
                "duration": 1000,
                "parsed": True,
                "score": [5, 15],
                "lead": [0] * 20,
                "swings": [],
                "players": [{"hero": f"Hero{i}", "dead": [], "hero_healing": 0, "net_worth": nws[i]} for i in range(10)],
            }
            (td / f"{k_sup}.report").write_text(json.dumps(sup_rep))
            sup_meta = {
                "radiant_win": False,
                "duration": 1000,
                "players": [{"gold_t": [], "purchase_log": [], "buyback_log": []} for _ in range(10)],
                "teamfights": [
                    fake_tf(400, 430, my_d=2, en_d=0, my_gold=-1000, overrides={4: {"deaths": 0, "damage": 0, "healing": 0}}),
                    fake_tf(700, 730, my_d=2, en_d=0, my_gold=-1500, overrides={4: {"deaths": 0, "damage": 0, "healing": 0}}),
                ],
                "objectives": [],
            }
            (td / "2002.json").write_text(json.dumps(sup_meta))
            sup_res = mistakes.compute(k_sup)
            assert [it["t"] for it in sup_res["items"] if "miss" in it["tags"]] == [700], sup_res["items"]

            # 4. Russian plurals for counts like 5 (enemies, again, miss) and summary phrasing.
            assert mistakes._summary_line([{"t": i, "from": i, "until": i + 10, "range": False, "scope": "macro", "score": 100, "tags": ["again"], "title": "x"} for i in range(2)]) == (
                "Главное: 2 раза умирал снова меньше чем через две минуты"
            )
            assert mistakes._summary_line([{"t": i, "from": i, "until": i + 10, "range": False, "scope": "macro", "score": 100, "tags": ["again"], "title": "x"} for i in range(5)]) == (
                "Главное: 5 раз умирал снова меньше чем через две минуты"
            )
            assert mistakes._summary_line([{"t": i, "from": i, "until": i + 10, "range": False, "scope": "macro", "score": 100, "tags": ["miss"], "title": "x"} for i in range(5)]) == (
                "Главное: пропустил 5 проигранных драк, оставшись далеко от команды"
            )
            assert mistakes._plural_ru(5, "враг", "врага", "врагов") == "врагов"
            assert mistakes._plural_ru(2, "враг", "врага", "врагов") == "врага"
            assert mistakes._dist_k(12978) == "13 тыс."
            assert mistakes._dist_k(7540) == "7.5 тыс."
            assert mistakes.CACHE_VER >= 4

            # 5. Macro detectors (late_join, pointless_fight, farm_gap, lane, no_convert, base, wards) and excuses.
            k_mac = "3001-0"
            mlines = []
            # late_join + pointless_fight at TF 1200..1240 (death 1230, respawn 1270):
            # Radiant slot 0 walks from (-1500, 500) quietly outside -> (2000, 1000) on enemy half while allies 1 & 2 are already dead!
            for s in range(1185, 1275):
                if s <= 1210:
                    p0 = (-1500, 500)
                elif s <= 1220:
                    frac = (s - 1210) / 10.0
                    p0 = (int(-1500 + 3400 * frac), int(500 + 500 * frac))
                else:
                    p0 = (1900, 1000)
                dead0 = 1 if 1230 <= s < 1270 else 0
                u = base_units({
                    0: {1: p0[0], 2: p0[1], 6: dead0},
                    1: {1: 2000, 2: 1000, 6: 1},
                    2: {1: 2000, 2: 1000, 6: 1},
                    3: {1: -5000, 2: -5000},
                    4: {1: -5000, 2: -5000},
                    5: {1: 2000, 2: 1000},
                    6: {1: 2100, 2: 1000},
                    7: {1: 2000, 2: 1100},
                })
                mlines.append(t_line(s, u))

            # Excuse for pointless_fight: TF 1400..1430 (death 1420) on enemy half, but player was jumped in place (no approach).
            for s in range(1385, 1432):
                u = base_units({
                    0: {1: 2000, 2: 1000, 6: 1 if s >= 1420 else 0},
                    5: {1: 2100, 2: 1000},
                    6: {1: 2200, 2: 1000},
                })
                mlines.append(t_line(s, u))

            # farm_gap minutes 15..18 (900..1140): alive, walking across map, < 2 lh/min, no TF/tower dmg/kills.
            for s in range(900, 1140, 10):
                step = (s - 900) // 10
                px = -3000 + (step % 12) * 500
                py = -3000 + (step % 12) * 200
                mlines.append(t_line(s, base_units({0: {1: px, 2: py}})))

            # no_convert: early TF at 300..330 (< 15:00) must be SKIPPED;
            # 3 late won TFs at 1500..1530 (3:1), 1600..1630 (4:0), 1700..1730 (3:0) -> at most 2 kept (1600 & 1700, biggest diff);
            # converted TF 1750..1780 (tower at 1800) excused.
            for s in (300, 325, 328, 330, 1500, 1525, 1528, 1530, 1600, 1625, 1628, 1630, 1700, 1725, 1728, 1730, 1750, 1775, 1778, 1780):
                mlines.append(t_line(s, base_units({0: {1: 0, 2: 0}})))

            # base fall at 1900 (own T3 top) while alive far away at (4000, 4000) -> fires;
            # base fall at 2050 (own T3 bot) while enemy tower falls at 2060 (split push) -> excused!
            for s in (1898, 1899, 1900, 2048, 2049, 2050):
                mlines.append(t_line(s, base_units({0: {1: 4000, 2: 4000}})))

            (td / f"{k_mac}.txt").write_text("\n".join(mlines) + "\n")

            # lh_t: at min 10 -> 31 lh vs enemy lane core 62 lh (50% < 70% -> lane fires with "31 крип" and "на 31 крип"!);
            # min 15..18 -> +0, +1, +0, +1 lh (farm_gap fires!); other mins +9 lh/min -> own avg > 3/min.
            lh0 = [int(round(i * 3.1)) for i in range(11)]
            for mn in range(11, 36):
                inc = 0 if mn in (16, 18) else 1 if mn in (17, 19) else 9
                lh0.append(lh0[-1] + inc)
            lh5 = [int(round(i * 6.2)) for i in range(11)] + [62 + (mn - 10) * 8 for mn in range(11, 36)]

            m_ps = []
            for i in range(10):
                m_ps.append({
                    "lane": 1 if i in (0, 5) else 2,
                    "lane_role": 1 if i == 0 else (3 if i == 5 else 2),
                    "lh_t": lh0 if i == 0 else (lh5 if i == 5 else [i * 2] * 36),
                    "gold_t": [m * 400 for m in range(36)],
                    "tower_damage_t": [0] * 36,
                    "gold_reasons": {"13": 9000, "14": 3000},
                    "life_state_dead": 100,
                    "kills_log": [],
                    "assists_log": [],
                    "obs_log": [],
                    "purchase_log": [],
                    "buyback_log": [],
                })
            r_ps = [{"hero": f"Hero{i}", "dead": [], "hero_healing": 0, "net_worth": nws[i]} for i in range(10)]
            r_ps[0]["dead"] = [[1230, "Hero5"], [1420, "Hero5"]]
            (td / f"{k_mac}.report").write_text(json.dumps({
                "id": 3001, "player": 0, "won": False, "duration": 2200, "parsed": True,
                "score": [15, 25], "lead": [0] * 38, "swings": [], "players": r_ps,
            }))
            (td / "3001.json").write_text(json.dumps({
                "radiant_win": False, "duration": 2200, "players": m_ps,
                "teamfights": [
                    fake_tf(300, 330, my_d=0, en_d=3, my_gold=1500, overrides={0: {"deaths": 0, "damage": 900}, 5: {"deaths": 1}, 6: {"deaths": 1}, 7: {"deaths": 1}}),
                    fake_tf(1200, 1240, my_d=3, en_d=0, my_gold=-2000, overrides={0: {"deaths": 1, "damage": 400}}),
                    fake_tf(1400, 1430, my_d=2, en_d=0, my_gold=-1500, overrides={0: {"deaths": 1, "damage": 300}}),
                    fake_tf(1500, 1530, my_d=1, en_d=3, my_gold=1800, overrides={0: {"deaths": 0, "damage": 1000}, 5: {"deaths": 1}, 6: {"deaths": 1}, 7: {"deaths": 1}}),
                    fake_tf(1600, 1630, my_d=0, en_d=4, my_gold=2500, overrides={0: {"deaths": 0, "damage": 1200}, 5: {"deaths": 1}, 6: {"deaths": 1}, 7: {"deaths": 1}, 8: {"deaths": 1}}),
                    fake_tf(1700, 1730, my_d=0, en_d=3, my_gold=2000, overrides={0: {"deaths": 0, "damage": 1100}, 5: {"deaths": 1}, 6: {"deaths": 1}, 7: {"deaths": 1}}),
                    fake_tf(1750, 1780, my_d=0, en_d=3, my_gold=2000, overrides={0: {"deaths": 0, "damage": 1200}, 5: {"deaths": 1}, 6: {"deaths": 1}, 7: {"deaths": 1}}),
                ],
                "objectives": [
                    {"type": "building_kill", "time": 1800, "key": "npc_dota_badguys_tower1_mid"},
                    {"type": "building_kill", "time": 1900, "key": "npc_dota_goodguys_tower3_top"},
                    {"type": "building_kill", "time": 2050, "key": "npc_dota_goodguys_tower3_bot"},
                    {"type": "building_kill", "time": 2060, "key": "npc_dota_badguys_tower2_top"},
                ],
            }))
            mac_res = mistakes.compute(k_mac)
            mac_by_tag = {tag: it for it in mac_res["items"] for tag in it["tags"]}
            assert "late_join" in mac_by_tag and "pointless_fight" in mac_by_tag, mac_res["items"]
            assert mac_by_tag["late_join"]["t"] == 1230 and mac_by_tag["pointless_fight"]["t"] == 1230, "must merge on same death"
            assert any("примерно" in c for c in mac_by_tag["late_join"]["cost"]), mac_by_tag["late_join"]["cost"]
            # Jumped-in-place death at 1420 must NOT trigger pointless_fight.
            assert not any(it["t"] == 1420 and "pointless_fight" in it["tags"] for it in mac_res["items"])
            assert "farm_gap" in mac_by_tag and mac_by_tag["farm_gap"]["range"] is True
            assert "бегал по карте" in " ".join(mac_by_tag["farm_gap"]["facts"])
            assert "lane" in mac_by_tag and mac_by_tag["lane"]["range"] is True
            assert "31 крип " in mac_by_tag["lane"]["facts"][0], mac_by_tag["lane"]["facts"]
            assert "на 31 крип к 10:00" in mac_by_tag["lane"]["cost"][0], mac_by_tag["lane"]["cost"]
            # no_convert: early 300 skipped, converted 1750 skipped, capped at top 2 (1600 and 1700), ranked AFTER all personal mistakes!
            nc_items = [it for it in mac_res["items"] if it["tags"] == ["no_convert"]]
            assert [it["from"] for it in nc_items] == [1600, 1700], nc_items
            assert all("зови " in it["fix"][0] and "зовите" not in it["fix"][0] for it in nc_items), nc_items
            assert mac_res["items"][-2:] == nc_items, "no_convert must rank after every personal mistake"
            assert "не дожала" not in mac_res["summary"], f"no_convert must not dominate summary: {mac_res['summary']}"
            assert "base" in mac_by_tag and mac_by_tag["base"]["t"] == 1900
            assert not any(it["t"] == 2050 and "base" in it["tags"] for it in mac_res["items"]), "split-push base excused"

            # Summary ignores no_convert when a personal micro item exists, and uses no_convert only when alone.
            only_nc = [
                {"t": 1200, "from": 1170, "until": 1200, "range": True, "scope": "macro", "score": 200, "tags": ["no_convert"], "title": "Не дожали"},
                {"t": 1500, "from": 1470, "until": 1500, "range": True, "scope": "macro", "score": 200, "tags": ["no_convert"], "title": "Не дожали"},
            ]
            one_micro = [{"t": 900, "from": 890, "until": 903, "range": False, "scope": "micro", "score": 500, "tags": ["save"], "title": "Умер с BKB"}]
            assert "не дожала" not in mistakes._summary_line(only_nc + one_micro)
            assert "не дожала" in mistakes._summary_line(only_nc)

            # Support who is 3rd by net worth but placed >= 3 obs wards must NOT trigger lane or farm_gap.
            k_rich_sup = "3003-2"
            (td / f"{k_rich_sup}.txt").write_text("\n".join(mlines) + "\n")
            rs_players = [{"hero": f"Hero{i}", "dead": [], "hero_healing": 0, "net_worth": nws[i], "obs_placed": 5 if i == 2 else 0} for i in range(10)]
            (td / f"{k_rich_sup}.report").write_text(json.dumps({
                "id": 3003, "player": 2, "won": False, "duration": 2200, "parsed": True,
                "score": [15, 25], "lead": [0] * 38, "swings": [], "players": rs_players,
            }))
            rs_m_ps = [dict(p) for p in m_ps]
            rs_m_ps[2] = dict(m_ps[0], lane=1, lane_role=1, obs_placed=5)
            (td / "3003.json").write_text(json.dumps({
                "radiant_win": False, "duration": 2200, "players": rs_m_ps, "teamfights": [], "objectives": [],
            }))
            rs_res = mistakes.compute(k_rich_sup)
            rs_tags = {tag for it in rs_res["items"] for tag in it["tags"]}
            assert "lane" not in rs_tags and "farm_gap" not in rs_tags, rs_res["items"]

            # Core with own avg < 3 lh/min (even if enemy core >= 4 lh/min) must NOT trigger farm_gap.
            k_low_avg = "3004-0"
            (td / f"{k_low_avg}.txt").write_text("\n".join(mlines) + "\n")
            la_m_ps = [dict(p) for p in m_ps]
            # Own avg from min 10..35: only +2 lh/min (except 0 in 15..18) -> < 3 lh/min!
            lh_slow = [40] * 11
            for mn in range(11, 36):
                lh_slow.append(lh_slow[-1] + (0 if mn in (16, 17, 18, 19) else 2))
            la_m_ps[0] = dict(m_ps[0], lh_t=lh_slow)
            (td / f"{k_low_avg}.report").write_text(json.dumps({
                "id": 3004, "player": 0, "won": False, "duration": 2200, "parsed": True,
                "score": [15, 25], "lead": [0] * 38, "swings": [],
                "players": [{"hero": f"Hero{i}", "dead": [], "hero_healing": 0, "net_worth": nws[i], "obs_placed": 0} for i in range(10)],
            }))
            (td / "3004.json").write_text(json.dumps({
                "radiant_win": False, "duration": 2200, "players": la_m_ps, "teamfights": [], "objectives": [],
            }))
            la_res = mistakes.compute(k_low_avg)
            assert not any("farm_gap" in it["tags"] for it in la_res["items"]), la_res["items"]

            # Creep plural checks: 31 крип, 32 крипа, 35 крипов.
            assert f"31 {mistakes._plural_ru(31, 'крип', 'крипа', 'крипов')}" == "31 крип"
            assert f"32 {mistakes._plural_ru(32, 'крип', 'крипа', 'крипов')}" == "32 крипа"
            assert f"35 {mistakes._plural_ru(35, 'крип', 'крипа', 'крипов')}" == "35 крипов"

            # 6. Support wards detector (gap >= 8 min while alive) vs excuse (core or mostly dead).
            k_w = "3002-4"
            w_lines = [t_line(s, base_units({4: {1: 0, 2: 0, 6: 0 if s < 1000 else 1}})) for s in range(0, 1801, 30)]
            (td / f"{k_w}.txt").write_text("\n".join(w_lines) + "\n")
            (td / f"{k_w}.report").write_text(json.dumps({
                "id": 3002, "player": 4, "won": False, "duration": 1800, "parsed": True,
                "score": [10, 20], "lead": [0] * 31, "swings": [],
                "players": [{"hero": f"Hero{i}", "dead": [], "hero_healing": 0, "net_worth": nws[i]} for i in range(10)],
            }))
            (td / "3002.json").write_text(json.dumps({
                "radiant_win": False, "duration": 1800,
                "players": [{"obs_log": [{"time": 600}] if i == 4 else []} for i in range(10)],
                "teamfights": [], "objectives": [],
            }))
            w_res = mistakes.compute(k_w)
            # 0..600 (10 min, alive) fires; 600..1800 (mostly dead from 1000..1800 -> >66% dead) is excused!
            ward_items = [it for it in w_res["items"] if "wards" in it["tags"]]
            assert len(ward_items) == 1 and ward_items[0]["from"] == 0 and ward_items[0]["until"] == 600, ward_items

            # No double-counted buildings: tower3 at 1355 belongs ONLY to 1340 (latest), NOT 1300!
            assert any("T3 мид" in c for c in by_t[1340]["cost"]), by_t[1340]["cost"]
            assert not any("T3 мид" in c for c in by_t[1300]["cost"]), by_t[1300]["cost"]
            assert any("Рошана" in c for c in by_t[1700]["cost"]), by_t[1700]["cost"]

            # Ranking: 1700 (key fight + Roshan + -3500g + late) must be #1.
            assert res["items"][0]["t"] == 1700, [(it["t"], it["score"]) for it in res["items"]]

            # Build entry from odd_items.
            assert res["build"] and res["build"]["items"][0]["name"] == "Dagon"

            # Habits repetition flags.
            h_map = {h["id"]: h["repeated"] for h in res["habits"]}
            assert h_map == {"outnumbered": True, "save:Black_King_Bar": True, "save:ForceStaff": False}, h_map

            # HTTP endpoint test.
            app = Starlette(routes=[])
            mistakes.install(app)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
                assert (await c.get("/mistakes?key=bad")).status_code == 400
                r_ok = await c.get(f"/mistakes?key={key}")
                assert r_ok.status_code == 200 and r_ok.json()["available"] is True
                assert len(r_ok.json()["items"]) == 4

        finally:
            replay.DATA = orig_data
            mistakes.DATA = orig_mdata
            coach.DATA = orig_cdata
            habits.FILE = orig_hfile
            dota.abilities = orig_ab
            dota.items = orig_it


asyncio.run(main())
print("OK: mistakes")
