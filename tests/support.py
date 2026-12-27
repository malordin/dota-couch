"""The support facts: ult, wards, saves. Run in the app image:

docker run --rm -v ./tests:/app/tests:ro <image> python -B tests/support.py
"""

import sys, tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mistakes_detectors as det
import support

det._is_active_ult = lambda name, spells: True
det._ult_display = lambda name, spells: "Winter's Curse"

players = [dict(unit=f"npc_dota_hero_{n}", hero=f"Hero{n}", dead=[]) for n in range(10)]
players[1]["dead"] = [[100, "x"]]  # next to the player
players[2]["dead"] = [[200, "x"]]  # far away


def shot(curse="possible", embrace="possible", far=()):
    units = [[f"u{n}", 5000 if n in far else n * 10, 0, 2 if n < 5 else 3, 0, 0, 0] for n in range(10)]
    return dict(units=units, flags=[], ult="Wyvern_Curse",
                buttons={"Wyvern_Curse": [curse, 0, 200], "Winter_Wyvern_ColdEmbrace": [embrace, 0, 100]})


seen = {s: shot() for s in range(40, 51, 2)}
seen.update({98: shot(), 198: shot(far=(2,))})
ctx = SimpleNamespace(
    players=players, idx=0, duration=2400, spells={}, seen=seen,
    teamfights=[{"start": 40, "end": 50}],
    me_m={"obs_log": [{"time": 780}, {"time": 900}], "sen_log": [{"time": 60}], "observer_kills": 2,
          "purchase_log": [{"key": "smoke_of_deceit"}], "camps_stacked": 1},
)
assert {40, 42, 97, 98, 199} <= support.wanted(players, 0, ctx.teamfights)

with tempfile.TemporaryDirectory() as folder:
    txt = Path(folder) / "m.txt"
    txt.write_text(
        "E 300000 ABILITY npc_dota_hero_0 npc_dota_hero_3 winter_wyvern_cold_embrace 0\n"
        "E 600000 ABILITY npc_dota_hero_0 npc_dota_hero_7 wyvern_curse 0\n"
        "E 700000 ABILITY npc_dota_hero_4 npc_dota_hero_3 winter_wyvern_cold_embrace 0\n"
    )
    found = support.facts(ctx, txt)

lines = found["lines"]
assert lines["Ульт"] == ["Winter's Curse нажат раз: 1: 10:00", "Был в драке с готовым ультом и не нажал: 0:40"], lines["Ульт"]
assert lines["Сейвы"] == ["Cold Embrace на союзников: 1 (Hero3 1)", "1:40 Hero1 умер рядом, а готово было: Cold Embrace"], lines["Сейвы"]
assert found["observers"] == [780, 900] and found["gaps"] == [[0, 780], [900, 2400]]
assert "Без твоих обсерверов: 0:00-13:00 (13 мин), 15:00-40:00 (25 мин)" in lines["Варды"]
assert lines["Ещё"][0] == "Стаков лагерей: 1. Смоков купил: 1"
print("OK: support")
