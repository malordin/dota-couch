"""Proven match mistakes (macro decisions and micro buttons) ranked by what they cost. No model calls."""

import collections
from dataclasses import dataclass
import json
import time

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

import coach
import dota
import habits
import mistakes_detectors as det
import support
from mistakes_detectors import (
    LANES,
    NEAR,
    TOWER_POS,
    TP_BUTTONS,
    _building_pos,
    _death_title,
    _describe_buildings,
    _dist_k,
    _entered_by_choice,
    _fight_center,
    _fmt_int,
    _is_active_ult,
    _join_ru,
    _plural_ru,
    _resolve_ability,
    _save_display,
    _tm,
    _tp_status,
    _ult_display,
)
from replay import DATA, HARD, frame, open_timeline, store

CACHE_VER = 5

MACRO_TAGS = frozenset({
    "late_join",
    "pointless_fight",
    "farm_gap",
    "lane",
    "no_convert",
    "base",
    "wards",
    "outnumbered",
    "blind",
    "again",
    "miss",
})
MICRO_TAGS = frozenset({"save", "ult", "idle_ult"})


@dataclass
class MatchCtx:
    idx: int
    players: list
    m_players: list
    me_rep: dict
    me_m: dict
    duration: int
    my_radiant: bool
    my_slots: range
    enemy_slots: range
    my_tag: str
    enemy_tag: str
    my_team_id: int
    enemy_team_id: int
    vis_col: int
    own_base: tuple
    is_core: bool
    is_farming_core: bool
    miss_min_t: int
    farm_gpm: float
    spells: dict
    teamfights: list
    kf_starts: set
    loser_cutoff: float
    all_buildings: list
    own_buildings: list
    enemy_buildings: list
    own_roshans: list
    enemy_roshans: list
    all_roshans: list
    my_deaths: list
    lost_tfs: list
    won_tfs: list
    died_lost_tfs: list
    base_falls: list
    me_lh: list
    low_lh_mins: set
    ward_gaps: list
    seen: dict
    ally_deaths: list
    enemy_deaths_all: list
    enemy_hero_slot: dict
    quick_bb: dict
    lead: list


def _signed_gold(v):
    sign = "+" if v >= 0 else "-"
    return f"{sign}{_fmt_int(v)}"


def _signed_k(v):
    sign = "+" if v >= 0 else "-"
    a = abs(v)
    if a >= 1000:
        return f"{sign}{a / 1000:.1f}к"
    return f"{sign}{_fmt_int(a)}"


def _scope_summary(items, scope):
    if not items:
        return ""
    total = len(items)
    counts = collections.Counter(
        tag for it in items for tag in it["tags"] if (tag in MACRO_TAGS if scope == "macro" else tag in MICRO_TAGS)
    )
    if not counts:
        return ""
    order = (
        ("late_join", "pointless_fight", "base", "farm_gap", "lane", "outnumbered", "blind", "miss", "no_convert", "again", "wards")
        if scope == "macro"
        else ("save", "ult", "idle_ult")
    )
    top_tag, top_n = max(counts.items(), key=lambda kv: (kv[1], -order.index(kv[0]) if kv[0] in order else -99))
    if top_n >= 2:
        mom = _plural_ru(total, "момента", "моментов", "моментов")
        phrases = {
            "outnumbered": f"в {top_n} из {total} {mom} тебя ловят одного или в меньшинстве",
            "save": f"в {top_n} из {total} {mom} умираешь с готовым сейвом",
            "ult": f"в {top_n} из {total} {mom} умираешь с готовым ультом",
            "blind": f"в {top_n} из {total} {mom} выходишь вслепую без своих рядом",
            "again": f"{top_n} {_plural_ru(top_n, 'раз', 'раза', 'раз')} умирал снова меньше чем через две минуты",
            "miss": f"пропустил {top_n} {_plural_ru(top_n, 'проигранную драку', 'проигранные драки', 'проигранных драк')}, оставшись далеко от команды",
            "idle_ult": f"в {top_n} {_plural_ru(top_n, 'проигранной драке', 'проигранных драках', 'проигранных драках')} выжил с готовым ультом",
            "late_join": f"{top_n} {_plural_ru(top_n, 'раз', 'раза', 'раз')} лез в уже проигранный файт",
            "pointless_fight": f"{top_n} {_plural_ru(top_n, 'раз', 'раза', 'раз')} ввязался в драку на чужой половине без объекта",
            "farm_gap": f"{top_n} {_plural_ru(top_n, 'раз', 'раза', 'раз')} проседал по фарму на несколько минут",
            "no_convert": f"{top_n} {_plural_ru(top_n, 'раз', 'раза', 'раз')} команда не дожала объекты после выигранного файта",
            "base": f"{top_n} {_plural_ru(top_n, 'раз', 'раза', 'раз')} базу ломали, пока ты был далеко",
            "wards": f"{top_n} {_plural_ru(top_n, 'раз', 'раза', 'раз')} команда подолгу играла без обзора",
        }
        return phrases.get(top_tag, f"повторяется ошибка ({top_n} из {total})")
    first = items[0]
    title = first["title"]
    when = f"{_tm(first['from'])}-{_tm(first['until'])}" if first.get("range") else _tm(first["t"])
    return f"самый дорогой момент на {when}, {title[:1].lower()}{title[1:]}"


def _summary_line(items):
    if not items:
        return ""
    # Team no_convert never makes the summary when any personal macro or micro mistake exists.
    personal_macro = [it for it in items if it["scope"] == "macro" and it["tags"] != ["no_convert"]]
    micro = [it for it in items if it["scope"] == "micro"]
    if personal_macro and micro:
        macro_weight = sum(it["score"] for it in personal_macro[:5])
        micro_weight = sum(it["score"] for it in micro[:5])
        ms = _scope_summary(personal_macro, "macro")
        ks = _scope_summary(micro, "micro")
        if macro_weight >= micro_weight:
            return f"Главное по решениям: {ms}; по кнопкам: {ks}"
        return f"Главное по кнопкам: {ks}; по решениям: {ms}"
    if personal_macro:
        return "Главное: " + _scope_summary(personal_macro, "macro")
    if micro:
        return "Главное: " + _scope_summary(micro, "micro")
    return "Главное: " + _scope_summary(items, "macro")


def _load_inputs(key):
    report_path = DATA / (key + ".report")
    txt_path = DATA / (key + ".txt")
    if not report_path.exists():
        return None, {"available": False, "reason": "Матч ещё не импортирован."}
    report = json.loads(report_path.read_text())
    if not txt_path.exists():
        return None, {"available": False, "reason": "Нет файла повтора для этого матча."}
    mid = key.split("-")[0]
    meta_path = DATA / (mid + ".json")
    if not report.get("parsed") or not meta_path.exists():
        return None, {"available": False, "reason": "Матч ещё не разобран OpenDota."}

    match = json.loads(meta_path.read_text())
    idx = report["player"]
    players = report.get("players") or []
    if idx >= len(players):
        return None, {"available": False, "reason": "Некорректные данные игрока в отчёте."}
    return (report, match, txt_path, idx), None


def _compute_farm_gpm(me_m, duration):
    # Player's own creep/neutral farm rate (gold per alive minute) for honest death opportunity-cost estimates.
    gr = me_m.get("gold_reasons") or {}
    creep_gold = int(gr.get("13") or 0) + int(gr.get("14") or 0)
    dead_total = int(me_m.get("life_state_dead") or 0)
    alive_sec = max(0, duration - dead_total)
    if creep_gold > 0 and alive_sec >= 300:
        return creep_gold / (alive_sec / 60.0)
    if len(me_m.get("gold_t") or []) >= 10 and alive_sec >= 300:
        gt = me_m["gold_t"]
        return max(0.0, (gt[-1] - gt[0]) / (alive_sec / 60.0))
    return 0.0


def _collect_objectives(report, match, my_radiant, my_tag, enemy_tag, my_team_id, enemy_team_id):
    objectives = match.get("objectives") or []
    radiant_win = match.get("radiant_win")
    if radiant_win is None and isinstance(report.get("won"), bool):
        radiant_win = report["won"] if my_radiant else not report["won"]
    loser_cutoff = float("inf")
    if radiant_win is not None:
        loser_tag = "badguys" if radiant_win else "goodguys"
        loser_cutoff = min(
            (
                int(e["time"])
                for e in objectives
                if e.get("type") == "building_kill"
                and isinstance(e.get("time"), (int, float))
                and loser_tag in str(e.get("key") or "")
                and ("tower4" in str(e.get("key") or "") or "fort" in str(e.get("key") or ""))
            ),
            default=float("inf"),
        )
    all_buildings = [
        (int(e["time"]), str(e.get("key") or ""))
        for e in objectives
        if e.get("type") == "building_kill"
        and isinstance(e.get("time"), (int, float))
        and coach._building_value(str(e.get("key") or "")) > 0
    ]
    own_buildings = [(t, k) for t, k in all_buildings if my_tag in k]
    enemy_buildings = [t for t, k in all_buildings if enemy_tag in k]
    own_roshans = [
        int(e["time"])
        for e in objectives
        if e.get("type") == "CHAT_MESSAGE_ROSHAN_KILL"
        and isinstance(e.get("time"), (int, float))
        and e.get("team") == my_team_id
    ]
    enemy_roshans = [
        int(e["time"])
        for e in objectives
        if e.get("type") == "CHAT_MESSAGE_ROSHAN_KILL"
        and isinstance(e.get("time"), (int, float))
        and e.get("team") == enemy_team_id
    ]
    all_roshans = own_roshans + enemy_roshans
    return loser_cutoff, all_buildings, own_buildings, enemy_buildings, own_roshans, enemy_roshans, all_roshans


def _plan_replay_reads(
    idx,
    duration,
    my_slots,
    enemy_slots,
    is_core,
    is_farming_core,
    m_players,
    me_m,
    teamfights,
    own_buildings,
    loser_cutoff,
    my_deaths,
):
    """Collects all seconds needed from the replay file and pre-filters candidate windows."""
    wanted = set()
    for t, _ in my_deaths:
        for s in range(max(0, t - 8), t + 1):
            wanted.add(s)

    lost_tfs = []
    won_tfs = []
    died_lost_tfs = []
    for i, tf in enumerate(teamfights):
        ps = tf["players"]
        st, en = int(tf["start"]), int(tf["end"])
        my_d = sum(ps[s].get("deaths") or 0 for s in my_slots)
        en_d = sum(ps[s].get("deaths") or 0 for s in enemy_slots)
        if my_d > en_d and not (ps[idx].get("deaths") or 0):
            lost_tfs.append((i, tf, my_d, en_d))
            for s in (st - 5, st - 2, st, st + 2, st + 5, en):
                if s >= 0:
                    wanted.add(s)
            for s in range(st, en + 1, 5):
                if s >= 0:
                    wanted.add(s)
        elif my_d > en_d and (ps[idx].get("deaths") or 0):
            died_lost_tfs.append((i, tf, my_d, en_d))
            for s in range(max(0, st - 15), en + 3):
                wanted.add(s)
            # Sample respawn window after death (every 2 s up to +140 s) for dead-time estimate.
            for dt, _ in my_deaths:
                if st - 2 <= dt <= en + 2:
                    for s in range(dt + 2, min(duration or dt + 140, dt + 140) + 1, 2):
                        wanted.add(s)
        elif en_d >= 3 and en_d - my_d >= 2 and not (ps[idx].get("deaths") or 0):
            won_tfs.append((i, tf, my_d, en_d))
            for s in (st, en, max(0, en - 2), max(0, en - 5)):
                if s >= 0:
                    wanted.add(s)

    # Seconds for base falls (own T3, rax, fort).
    base_falls = [
        (tb, bk)
        for tb, bk in own_buildings
        if any(w in bk for w in ("tower3", "rax", "fort"))
    ]
    for tb, _ in base_falls:
        for s in (tb - 2, tb - 1, tb):
            if s >= 0:
                wanted.add(s)

    # Seconds for farm_gap (farming cores, 10..35m, every 10 s for low-LH minutes).
    me_lh = me_m.get("lh_t") or []
    low_lh_mins = set()
    if is_farming_core and len(me_lh) > 13:
        for mn in range(10, min(35, len(me_lh) - 1)):
            if me_lh[mn + 1] - me_lh[mn] < 2:
                low_lh_mins.add(mn)
                for s in range(mn * 60, (mn + 1) * 60, 10):
                    wanted.add(s)

    # Seconds for wards (supports, every 30 s inside >= 8 min gaps).
    ward_gaps = []
    if not is_core and m_players:
        team_obs = sorted(
            int(e["time"])
            for s in my_slots
            if s < len(m_players)
            for e in (m_players[s].get("obs_log") or [])
            if isinstance(e.get("time"), (int, float))
        )
        end_w = int(min(duration, loser_cutoff)) if duration else 0
        if end_w >= 480:
            pts = [0] + [t for t in team_obs if 0 < t < end_w] + [end_w]
            for a, b in zip(pts, pts[1:]):
                if b - a >= 480:
                    ward_gaps.append((a, b))
                    for s in range(a, b + 1, 30):
                        wanted.add(s)

    return wanted, lost_tfs, won_tfs, died_lost_tfs, base_falls, me_lh, low_lh_mins, ward_gaps


def _read_replay_frames(txt_path, idx, wanted):
    seen = {}
    if not wanted:
        return seen
    with open_timeline(txt_path) as f:
        for line in f:
            if not line.startswith("T "):
                continue
            second = int(line.split(" ", 2)[1]) // 1000
            if second not in wanted or second in seen:
                continue
            a = line.split()
            shot = frame(a, idx)
            if shot:
                shot["ult"] = next((x.split(",")[1] for x in a[16:] if x.startswith("5,")), None)
                seen[second] = shot
    return seen


def _build_context(report, match, txt_path, idx):
    players = report.get("players") or []
    m_players = match.get("players") or []
    me_rep = players[idx]
    me_m = m_players[idx] if idx < len(m_players) else {}
    duration = int(report.get("duration") or match.get("duration") or 0)
    my_radiant = idx < 5
    my_slots = range(0, 5) if my_radiant else range(5, 10)
    enemy_slots = range(5, 10) if my_radiant else range(0, 5)
    my_tag = "goodguys" if my_radiant else "badguys"
    enemy_tag = "badguys" if my_radiant else "goodguys"
    my_team_id = 2 if my_radiant else 3
    enemy_team_id = 3 if my_radiant else 2
    vis_col = 4 if my_radiant else 5
    own_base = (-5850, -5350) if my_radiant else (5550, 5150)

    # Same role rule as web/lib/verdict.ts: the two lowest net worth heroes of the team are supports.
    my_nw = int(me_rep.get("net_worth") or 0)
    is_core = sum(1 for s in my_slots if int(players[s].get("net_worth") or 0) < my_nw) >= 2
    obs_placed = int(
        me_rep.get("obs_placed")
        if me_rep.get("obs_placed") is not None
        else (me_m.get("obs_placed") if me_m.get("obs_placed") is not None else len(me_m.get("obs_log") or []))
    )
    is_farming_core = is_core and obs_placed < 3
    miss_min_t = 1200 if is_core else 600
    farm_gpm = _compute_farm_gpm(me_m, duration)

    try:
        spells = dota.abilities()
    except Exception:
        spells = {}

    teamfights = [
        tf
        for tf in (match.get("teamfights") or [])
        if tf.get("start") is not None and tf.get("end") is not None and len(tf.get("players") or []) >= 10
    ]
    key_fights = coach._pick_key_fights(report, match)
    kf_starts = {f["start"] for f in key_fights}

    (
        loser_cutoff,
        all_buildings,
        own_buildings,
        enemy_buildings,
        own_roshans,
        enemy_roshans,
        all_roshans,
    ) = _collect_objectives(report, match, my_radiant, my_tag, enemy_tag, my_team_id, enemy_team_id)

    my_deaths = [(int(t), str(killer)) for t, killer in (me_rep.get("dead") or [])]
    wanted, lost_tfs, won_tfs, died_lost_tfs, base_falls, me_lh, low_lh_mins, ward_gaps = _plan_replay_reads(
        idx,
        duration,
        my_slots,
        enemy_slots,
        is_core,
        is_farming_core,
        m_players,
        me_m,
        teamfights,
        own_buildings,
        loser_cutoff,
        my_deaths,
    )
    if not is_core:
        wanted |= support.wanted(players, idx, teamfights)
    seen = _read_replay_frames(txt_path, idx, wanted)

    ally_deaths = [
        (int(t), slot, players[slot]["hero"])
        for slot in my_slots
        if slot != idx
        for t, _ in (players[slot].get("dead") or [])
    ]
    enemy_deaths_all = [
        (int(t), slot)
        for slot in enemy_slots
        for t, _ in (players[slot].get("dead") or [])
    ]
    enemy_hero_slot = {players[s]["hero"]: s for s in enemy_slots}
    quick_bb = {int(dt): int(bb) for bb, dt in (me_rep.get("quick") or [])}
    lead = report.get("lead") or []

    return MatchCtx(
        idx=idx,
        players=players,
        m_players=m_players,
        me_rep=me_rep,
        me_m=me_m,
        duration=duration,
        my_radiant=my_radiant,
        my_slots=my_slots,
        enemy_slots=enemy_slots,
        my_tag=my_tag,
        enemy_tag=enemy_tag,
        my_team_id=my_team_id,
        enemy_team_id=enemy_team_id,
        vis_col=vis_col,
        own_base=own_base,
        is_core=is_core,
        is_farming_core=is_farming_core,
        miss_min_t=miss_min_t,
        farm_gpm=farm_gpm,
        spells=spells,
        teamfights=teamfights,
        kf_starts=kf_starts,
        loser_cutoff=loser_cutoff,
        all_buildings=all_buildings,
        own_buildings=own_buildings,
        enemy_buildings=enemy_buildings,
        own_roshans=own_roshans,
        enemy_roshans=enemy_roshans,
        all_roshans=all_roshans,
        my_deaths=my_deaths,
        lost_tfs=lost_tfs,
        won_tfs=won_tfs,
        died_lost_tfs=died_lost_tfs,
        base_falls=base_falls,
        me_lh=me_lh,
        low_lh_mins=low_lh_mins,
        ward_gaps=ward_gaps,
        seen=seen,
        ally_deaths=ally_deaths,
        enemy_deaths_all=enemy_deaths_all,
        enemy_hero_slot=enemy_hero_slot,
        quick_bb=quick_bb,
        lead=lead,
    )


def _attribute_objectives(raw, own_buildings, enemy_roshans):
    """Attributes each lost own building and enemy Roshan to at most one mistake (the latest covering one)."""
    # Exclude non-death/non-fight macro ranges (farm_gap, lane, wards) from absorbing buildings unrelated to them.
    attr_candidates = [
        r for r in raw if r["kind"] in ("death", "fight") or "base" in r["tags"]
    ]
    attr_candidates.sort(key=lambda r: (r["win_end"], r["t"]))
    for tb, bkey in own_buildings:
        for r in reversed(attr_candidates):
            if r["win_start"] <= tb <= r["win_end"] + 60:
                r["buildings"].append(bkey)
                break
    for tr in enemy_roshans:
        for r in reversed(attr_candidates):
            if r["win_start"] <= tr <= r["win_end"] + 60:
                r["roshan"] = True
                break


def _rank_mistakes(raw, duration):
    """Builds cost descriptions, scopes, and ranking scores, then sorts mistakes."""
    items = []
    for r in raw:
        cost = []
        obj_val = sum(coach._building_value(bk) for bk in r["buildings"])
        if r["buildings"]:
            cost.append("потеряли " + _describe_buildings(r["buildings"]))
        if r["roshan"]:
            obj_val += 1500
            cost.append("враги забрали Рошана")

        gold_pen = 0.0
        if r["kind"] == "death":
            if r["died_after"]:
                n = len(r["died_after"])
                cost.append(f"следом {'умер' if n == 1 else 'умерли'} {_join_ru(r['died_after'][:3])}")
            if r["lead_before"] is not None and r["lead_after"] is not None:
                drop = r["lead_before"] - r["lead_after"]
                if drop >= 500:
                    gold_pen = drop * 0.5
                    cost.append(f"лид {_signed_k(r['lead_before'])} → {_signed_k(r['lead_after'])}")
        elif r["kind"] == "fight":
            if r["fight_score_text"]:
                cost.append(r["fight_score_text"])
            if r["fight_gold"] < 0:
                gold_pen = abs(r["fight_gold"]) * 0.8
                cost.append(f"{_signed_gold(r['fight_gold'])} золота в драке")
            elif r["fight_gold"] > 0:
                cost.append(f"{_signed_gold(r['fight_gold'])} золота в драке")

        cost.extend(r["extra_cost"])

        base = (
            obj_val
            + gold_pen
            + r["extra_score"]
            + 400 * len(r["died_after"])
            + (2000 if r["in_key_fight"] else 0)
            + 400 * len(r["tags"])
            + (300 if set(r["tags"]) & {"save", "ult", "miss", "idle_ult"} else 0)
        )
        late = 1.0 + min(duration or 2400, max(0, r["t"])) / 1800.0
        rank = int(round(base * late))
        scope = "macro" if any(tag in MACRO_TAGS for tag in r["tags"]) else "micro"
        items.append(
            dict(
                t=r["t"],
                **{"from": r["from_t"]},
                until=r["until_t"],
                is_fight=r["is_fight"],
                range=r["is_range"],
                scope=scope,
                tags=r["tags"],
                title=r["title"],
                facts=r["facts"],
                cost=cost,
                fix=r["fix"],
                score=rank,
            )
        )

    # Personal mistakes always rank ahead of team-only no_convert items.
    items.sort(key=lambda x: (x["tags"] == ["no_convert"], -x["score"], x["t"]))
    return items


def _build_odd_items(me_rep):
    odd = me_rep.get("odd_items") or []
    if not odd:
        return None
    b_items = [
        {"name": str(row[0]), "cost": int(row[1]), "why": str(row[2]) if len(row) > 2 and row[2] else ""}
        for row in odd
        if len(row) >= 2
    ]
    if not b_items:
        return None
    return {
        "title": "Спорные предметы в сборке",
        "items": b_items,
    }


def _build_habits(items, matched_saves_all):
    all_tags = {tag for it in items for tag in it["tags"]}
    cur_habits = []
    for h in habits.current().get("list") or []:
        hid = str(h.get("id") or "")
        if hid == "outnumbered":
            rep = "outnumbered" in all_tags
        elif hid == "again":
            rep = "again" in all_tags
        elif hid == "ult":
            rep = "ult" in all_tags or "idle_ult" in all_tags
        elif hid.startswith("save:"):
            rep = hid.split(":", 1)[1] in matched_saves_all
        else:
            rep = False
        cur_habits.append({**h, "repeated": rep})
    return cur_habits


def compute(key):
    """Computes proven macro and micro mistakes for one match key."""
    loaded, err = _load_inputs(key)
    if err is not None:
        return err
    report, match, txt_path, idx = loaded
    ctx = _build_context(report, match, txt_path, idx)

    death_items, matched_saves_all, early_3ganks = det.detect_deaths(ctx)
    raw = [
        *death_items,
        *det.detect_lost_fights(ctx),
        *det.detect_no_convert(ctx),
        *det.detect_base_falls(ctx),
        *det.detect_farm_gaps(ctx),
        *det.detect_lane(ctx, early_3ganks),
        *det.detect_ward_gaps(ctx),
    ]

    _attribute_objectives(raw, ctx.own_buildings, ctx.enemy_roshans)
    items = _rank_mistakes(raw, ctx.duration)

    return {
        "available": True,
        "summary": _summary_line(items),
        "items": items,
        "build": _build_odd_items(ctx.me_rep),
        "habits": _build_habits(items, matched_saves_all),
        "support": None if ctx.is_core else support.facts(ctx, txt_path),
    }


def of(key):
    """Returns mistakes for a match, caching on disk only when computing took > 1 s."""
    path = DATA / (key + ".mistakes")
    # The answer holds the build and the habits too: a newer report or habits file makes it stale.
    newer = max((f.stat().st_mtime for f in (DATA / (key + ".report"), DATA / "habits.json") if f.exists()), default=0)
    if path.exists() and path.stat().st_mtime >= newer:
        try:
            cached = json.loads(path.read_text())
            if cached.get("v") == CACHE_VER:
                return {k: v for k, v in cached.items() if k != "v"}
        except (OSError, ValueError):
            pass
    t0 = time.monotonic()
    data = compute(key)
    elapsed = time.monotonic() - t0
    if data.get("available") and elapsed > 1.0:
        try:
            store(path, {"v": CACHE_VER, **data})
        except OSError:
            pass
    return data


async def route(req):
    key = req.query_params.get("key", "")
    if not key.replace("-", "").isdigit() or not (DATA / (key + ".report")).exists():
        return JSONResponse({"error": "Сначала импортируй матч"}, 400)
    return JSONResponse(await run_in_threadpool(of, key), headers={"Cache-Control": "no-store"})


def install(app):
    app.router.routes.insert(0, Route("/mistakes", route))
