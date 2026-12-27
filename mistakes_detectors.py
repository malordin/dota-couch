"""Detectors and domain helpers for proven match mistakes (deaths, teamfights, and macro)."""

import math

import dota
import habits
from replay import HARD

NEAR = habits.NEAR
TP_BUTTONS = ("TownPortalScroll", "TravelBoots", "TravelBoots_2")

LANES = (
    ("_top", "топ", "верхние"),
    ("_mid", "мид", "мидовые"),
    ("_bot", "низ", "нижние"),
)

# Approximate Dota 2 world coordinates of towers and Ancients for distance and base checks.
TOWER_POS = {
    "npc_dota_goodguys_tower1_top": (-6200, 1800),
    "npc_dota_goodguys_tower2_top": (-6100, -850),
    "npc_dota_goodguys_tower3_top": (-6600, -3400),
    "npc_dota_goodguys_tower1_mid": (-1550, -1400),
    "npc_dota_goodguys_tower2_mid": (-3500, -2800),
    "npc_dota_goodguys_tower3_mid": (-4650, -4150),
    "npc_dota_goodguys_tower1_bot": (4900, -6100),
    "npc_dota_goodguys_tower2_bot": (-500, -6200),
    "npc_dota_goodguys_tower3_bot": (-3950, -6100),
    "npc_dota_goodguys_tower4": (-5500, -5000),
    "npc_dota_goodguys_fort": (-5850, -5350),
    "npc_dota_badguys_tower1_top": (-4700, 6000),
    "npc_dota_badguys_tower2_top": (0, 6000),
    "npc_dota_badguys_tower3_top": (3550, 5750),
    "npc_dota_badguys_tower1_mid": (1050, 650),
    "npc_dota_badguys_tower2_mid": (2500, 2100),
    "npc_dota_badguys_tower3_mid": (4250, 3750),
    "npc_dota_badguys_tower1_bot": (6250, -1650),
    "npc_dota_badguys_tower2_bot": (6250, 350),
    "npc_dota_badguys_tower3_bot": (6350, 3050),
    "npc_dota_badguys_tower4": (5250, 4800),
    "npc_dota_badguys_fort": (5550, 5150),
}


def _building_pos(bkey):
    if bkey in TOWER_POS:
        return TOWER_POS[bkey]
    for side in ("goodguys", "badguys"):
        if side in bkey:
            for lane in ("top", "mid", "bot"):
                if bkey.endswith("_" + lane) and "rax" in bkey:
                    return TOWER_POS.get(f"npc_dota_{side}_tower3_{lane}")
            if "tower4" in bkey:
                return TOWER_POS.get(f"npc_dota_{side}_tower4")
            if "fort" in bkey:
                return TOWER_POS.get(f"npc_dota_{side}_fort")
    return None


def _tm(sec):
    sec = max(0, int(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def _fmt_int(v):
    return f"{int(round(abs(v))):,}".replace(",", "\u00a0")


def _dist_k(d):
    return f"{d / 1000:.1f}".removesuffix(".0") + " тыс."


def _join_ru(parts):
    if len(parts) <= 1:
        return parts[0] if parts else ""
    return ", ".join(parts[:-1]) + " и " + parts[-1]


def _describe_buildings(keys):
    out = []
    for suffix, lane, adj in LANES:
        lk = [k for k in keys if k.endswith(suffix)]
        if not lk:
            continue
        towers = ["T" + t[-1] for t in ("tower1", "tower2", "tower3") if any(t in k for k in lk)]
        melee = any("melee_rax" in k for k in lk)
        rng = any("range_rax" in k for k in lk)
        if towers and melee and rng:
            out.append(f"{', '.join(towers)} {lane} и обе казармы")
        elif towers and (melee or rng):
            out.append(f"{', '.join(towers)} {lane} и {'мили-казарму' if melee else 'рендж-казарму'}")
        elif towers:
            out.append(f"{', '.join(towers)} {lane}")
        elif melee and rng:
            out.append(f"{adj} казармы")
        elif melee:
            out.append(f"мили-казарму {lane}")
        elif rng:
            out.append(f"рендж-казарму {lane}")
    t4 = sum(1 for k in keys if "tower4" in k)
    if t4 == 1:
        out.append("T4")
    elif t4 >= 2:
        out.append("оба T4")
    if any("fort" in k for k in keys):
        out.append("трон")
    return _join_ru(out)


def _resolve_ability(name, spells):
    """Maps a replay ability class name to (key, info) using preloaded abilities."""
    if not name or not spells:
        return name, {}
    p = dota.plain(name)
    for k, info in spells.items():
        if dota.plain(k) == p:
            return k, info or {}
    if "_" in name:
        hero, rest = name.split("_", 1)
        hp, rp = dota.plain(hero), dota.plain(rest)
        for k, info in spells.items():
            if dota.plain(k).startswith(hp) and dota.plain((info or {}).get("dname") or "") == rp:
                return k, info or {}
    return name, {}


def _is_active_ult(name, spells):
    if not name:
        return False
    _, info = _resolve_ability(name, spells)
    beh = info.get("behavior")
    if beh == "Passive" or (isinstance(beh, list) and "Passive" in beh and not (set(beh) - {"Passive", "Hidden"})):
        return False
    value = info.get("cd") or 0
    try:
        cd = float(value[-1] if isinstance(value, list) else value)
    except (TypeError, ValueError, IndexError):
        cd = 0.0
    return cd >= 30


def _ult_display(name, spells):
    key, info = _resolve_ability(name, spells)
    return info.get("dname") or key or name


def _save_display(name):
    return habits.SAVES[name][1] if name in habits.SAVES else name


def _plural_ru(n, one, few, many):
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not (12 <= n % 100 <= 14):
        return few
    return many


def _fight_center(fr, ps, exclude=None):
    pts = [
        fr["units"][s][1:3]
        for s in range(min(10, len(ps), len(fr["units"])))
        if s != exclude
        and not fr["units"][s][6]
        and ((ps[s].get("deaths") or 0) > 0 or (ps[s].get("damage") or 0) > 0)
    ]
    if not pts:
        pts = [
            fr["units"][s][1:3]
            for s in range(min(10, len(ps), len(fr["units"])))
            if not fr["units"][s][6] and ((ps[s].get("deaths") or 0) > 0 or (ps[s].get("damage") or 0) > 0)
        ]
    if not pts:
        return None
    return (sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts))


def _tp_status(fr):
    """Returns 'ready', 'cd', or None when TP / Boots of Travel are not exposed in frame buttons."""
    if not fr:
        return None
    btns = fr.get("buttons") or {}
    for name in TP_BUTTONS:
        if name in btns:
            st = btns[name][0]
            if st == "possible":
                return "ready"
            if st == "cd":
                return "cd"
    return None


def _entered_by_choice(seen, idx, my_slots, enemy_slots, ps, st, dt):
    """Detects whether the player approached the fight from outside (1500+ shrink in <=12s or TP jump).

    Returns (start_sec, entry_sec, entry_center, via_tp) or None when the player was already in the skirmish.
    """
    secs = [s for s in range(max(0, st - 15), dt) if s in seen and not seen[s]["units"][idx][6]]
    if len(secs) < 2:
        return None

    def quiet_outside(s):
        # Must not already be in contact with enemies during the 3 s before choosing to enter.
        checked = [k for k in range(max(0, s - 3), s + 1) if k in seen and not seen[k]["units"][idx][6]]
        if not checked:
            return False
        return all(
            sum(
                1
                for n in enemy_slots
                if not seen[k]["units"][n][6]
                and math.dist(seen[k]["units"][n][1:3], seen[k]["units"][idx][1:3]) < 1600
            )
            == 0
            for k in checked
        )

    # 1. TP jump: moved >= 2200 in <= 4 s and landed within 2200 of the fight centre.
    for i in range(len(secs)):
        s1 = secs[i]
        for j in range(i - 1, -1, -1):
            s0 = secs[j]
            if s1 - s0 > 4:
                break
            jump = math.dist(seen[s0]["units"][idx][1:3], seen[s1]["units"][idx][1:3])
            if jump >= 2200:
                center = _fight_center(seen[s1], ps, exclude=idx)
                if center and math.dist(seen[s1]["units"][idx][1:3], center) <= 2200 and quiet_outside(s0):
                    return s0, s1, center, True
    # 2. Walked in: started quietly outside (>= 2000 from fight centre) and shrank >= 1500 in <= 12 s.
    best = None
    for i in range(len(secs)):
        s0 = secs[i]
        if not quiet_outside(s0):
            continue
        u0 = seen[s0]["units"]
        for j in range(i + 1, len(secs)):
            s1 = secs[j]
            if s1 - s0 > 12:
                break
            center = _fight_center(seen[s1], ps, exclude=idx)
            if not center:
                continue
            d0 = math.dist(u0[idx][1:3], center)
            d1 = math.dist(seen[s1]["units"][idx][1:3], center)
            shrink = d0 - d1
            if d0 >= 2000 and shrink >= 1500 and d1 <= 2500:
                if best is None or shrink > best[0]:
                    best = (shrink, s0, s1, center)
    if best is not None:
        return best[1], best[2], best[3], False
    return None


def _death_title(tags, ready_saves, ready_ult_name, enemies, allies, killer):
    if "late_join" in tags:
        return "Полез в проигранный файт"
    if "pointless_fight" in tags:
        return "Дрался ни за что"
    names = [*ready_saves, *([ready_ult_name] if ready_ult_name else [])]
    if "save" in tags and "ult" in tags:
        return f"Умер, не нажав {_join_ru(names)}"
    if "save" in tags:
        return f"Умер с готовым {_join_ru(ready_saves)}"
    if "ult" in tags:
        return f"Умер с готовым {ready_ult_name}"
    if "blind" in tags and "outnumbered" in tags:
        return f"Поймали вслепую одного против {enemies}"
    if "outnumbered" in tags:
        if allies == 0:
            return f"Поймали одного против {enemies}"
        return f"Приняли в меньшинстве ({allies + 1} против {enemies})"
    if "blind" in tags:
        return f"Вышел вслепую под {killer}"
    if "again" in tags:
        return "Вторая смерть подряд"
    return "Смерть"


def _tfs_covering(teamfights, t):
    return {i for i, tf in enumerate(teamfights) if int(tf["start"]) - 2 <= t <= int(tf["end"]) + 2}


def _estimate_dead_cost(ctx, dt):
    duration = ctx.duration
    respawn = next(
        (
            s
            for s in range(dt + 2, min(duration or dt + 140, dt + 140) + 1, 2)
            if s in ctx.seen and not ctx.seen[s]["units"][ctx.idx][6]
        ),
        None,
    )
    if respawn is None:
        return None
    dead_s = respawn - dt
    if dead_s <= 0:
        return None
    est = int(round(ctx.farm_gpm * (dead_s / 60.0))) if ctx.farm_gpm >= 40 else 0
    # A couple dozen gold (a support's farm) is no argument: only the time is told then.
    if est >= 150:
        return f"В таверне {dead_s} с: на твоём темпе фарма потеряно примерно {_fmt_int(est)} золота"
    return f"Просидел в таверне {dead_s} с"


def _enemy_core_slots(ctx, min_lh_idx):
    return [
        s
        for s in ctx.enemy_slots
        if s < len(ctx.m_players)
        and sum(
            1
            for e in ctx.enemy_slots
            if int(ctx.players[e].get("net_worth") or 0) < int(ctx.players[s].get("net_worth") or 0)
        )
        >= 2
        and len(ctx.m_players[s].get("lh_t") or []) > min_lh_idx
    ]


def _detect_tf_choices(ctx):
    """Pre-checks late_join and pointless_fight per lost teamfight where the player died."""
    tf_choice_by_death = {}
    died_tf_map = {i: (tf, my_d, en_d) for i, tf, my_d, en_d in ctx.died_lost_tfs}
    seen_choice_tfs = set()
    for t, _ in ctx.my_deaths:
        if t > ctx.loser_cutoff:
            continue
        for ti in sorted(_tfs_covering(ctx.teamfights, t)):
            if ti not in died_tf_map or ti in seen_choice_tfs:
                continue
            tf, my_d, en_d = died_tf_map[ti]
            st, en = int(tf["start"]), int(tf["end"])
            ps = tf["players"]
            entered = _entered_by_choice(ctx.seen, ctx.idx, ctx.my_slots, ctx.enemy_slots, ps, st, t)
            if not entered:
                continue
            s0, ent_s, center, via_tp = entered
            u0 = ctx.seen[s0]["units"]
            u_ent = ctx.seen[ent_s]["units"]
            # Count teammates already dead when the player chose to enter (s0) and at arrival (ent_s).
            dead_at_start = sum(1 for n in ctx.my_slots if n != ctx.idx and u0[n][6])
            dead_at_ent = sum(1 for n in ctx.my_slots if n != ctx.idx and u_ent[n][6])
            living_allies_near = 1 + sum(
                1 for n in ctx.my_slots if n != ctx.idx and not u_ent[n][6] and math.dist(u_ent[n][1:3], center) <= 2200
            )
            living_enemies_near = sum(
                1 for n in ctx.enemy_slots if not u_ent[n][6] and math.dist(u_ent[n][1:3], center) <= 2200
            )
            defending_base = math.dist(center, ctx.own_base) <= 4000 or math.dist(u_ent[ctx.idx][1:3], ctx.own_base) <= 4000

            ctags, cfacts, cfix = [], [], []
            if not defending_base and dead_at_start >= 2 and dead_at_ent >= 2 and living_allies_near < living_enemies_near:
                ctags.append("late_join")
                how = "Прилетел в драку" if via_tp else "Зашёл в драку"
                cfacts.append(
                    f"{how} на {_tm(ent_s)}, когда {dead_at_ent} "
                    f"{_plural_ru(dead_at_ent, 'союзник уже был мёртв', 'союзника уже были мертвы', 'союзников уже были мертвы')}, "
                    f"рядом было {living_allies_near} против {living_enemies_near}"
                )
                cfix.append(
                    "Лучше было не лезть в проигранный файт и добрать крипов."
                    if ctx.is_core
                    else "Лучше было отойти и не отдаваться вслед за командой."
                )

            # pointless_fight: enemy half, nothing at stake (no building within 60s nearby, no Roshan within 60s,
            # not within 2000 of an own standing tower, not sieging a standing enemy high-ground tower, not base defence).
            on_enemy_half = (center[0] + center[1] > 500) if ctx.my_radiant else (center[0] + center[1] < -500)
            if on_enemy_half and math.dist(center, ctx.own_base) > 4500:
                b_nearby = False
                for tb, bk in ctx.all_buildings:
                    if st - 60 <= tb <= en + 60:
                        bp = _building_pos(bk)
                        if bp is None or math.dist(center, bp) <= 3500:
                            b_nearby = True
                            break
                rosh_near = any(st - 60 <= tr <= en + 60 for tr in ctx.all_roshans)
                fallen_all = {bk for tb, bk in ctx.all_buildings if tb < en}
                near_own_tower = any(
                    ctx.my_tag in bk and bk not in fallen_all and math.dist(center, pos) <= 2000
                    for bk, pos in TOWER_POS.items()
                )
                near_enemy_hg = any(
                    ctx.enemy_tag in bk
                    and any(w in bk for w in ("tower3", "tower4", "fort"))
                    and bk not in fallen_all
                    and math.dist(center, pos) <= 2200
                    for bk, pos in TOWER_POS.items()
                )
                if not b_nearby and not rosh_near and not near_own_tower and not near_enemy_hg:
                    ctags.append("pointless_fight")
                    how = "Прилетел" if via_tp else "Полез"
                    cfacts.append(
                        f"{how} в проигранную драку ({en_d}:{my_d}) на чужой половине карты, когда рядом не падали вышки и не было Рошана"
                    )
                    cfix.append(
                        "Не принимай драки на чужой половине без цели: вышки или Рошана, лучше толкни линию и добери фарм."
                        if ctx.is_core
                        else "Не заходи глубоко на чужую половину без цели вроде вышки или Рошана."
                    )

            if ctags:
                seen_choice_tfs.add(ti)
                tf_choice_by_death[t] = (ctags, cfacts, cfix)
                break
    return tf_choice_by_death


def _check_blind_death(ctx, t, killer, around, me, enemies, eff_allies, tags, facts, fix):
    ks = ctx.enemy_hero_slot.get(killer)
    if ks is None:
        return
    f5 = next((ctx.seen[s] for s in (t - 5, t - 6, t - 4) if s in ctx.seen and not ctx.seen[s]["units"][ctx.idx][6]), None)
    if f5 is None:
        return
    me5 = f5["units"][ctx.idx]
    ku5 = f5["units"][ks]
    allies5 = sum(
        1
        for n, u in enumerate(f5["units"])
        if n != ctx.idx and u[3] == me5[3] and not u[6] and math.dist(u[1:3], me5[1:3]) < NEAR
    )
    kdist = min(
        math.dist(ku5[1:3], me5[1:3]),
        math.dist(around["units"][ks][1:3], me[1:3]),
    )
    if ku5[ctx.vis_col] == 0 and allies5 == 0 and kdist <= 3500:
        tags.append("blind")
        facts.append(f"За 5 с до смерти {killer} не был виден твоей команде, союзников рядом не было")
        if "outnumbered" in tags and eff_allies == 0:
            merged = (
                f"Не выходи в тёмную зону без обзора на {killer} и без команды: здесь тебя приняли {enemies} "
                f"{_plural_ru(enemies, 'враг', 'врага', 'врагов')}."
            )
            replaced = False
            for fi, tip in enumerate(fix):
                if "без команды:" in tip:
                    fix[fi] = merged
                    replaced = True
                    break
            if not replaced:
                fix.append(merged)
        else:
            fix.append(f"Не выходи в тёмную зону без обзора на {killer} и без союзников рядом.")


def _ready_buttons_before_death(before, spells):
    ult_cls = next((x["ult"] for x in reversed(before) if x["ult"]), None)
    ult_active = _is_active_ult(ult_cls, spells)
    ready = []
    for name in [*habits.SAVES, *([ult_cls] if ult_active else [])]:
        states = [x["buttons"][name][0] for x in before if name in x["buttons"]]
        if not states:
            continue
        if states.count("possible") >= 2 and "cd" not in states[states.index("possible") :]:
            ready.append(name)

    ready_saves_cls = [n for n in ready if n in habits.SAVES]
    ready_saves = [_save_display(n) for n in ready_saves_cls]
    ready_ult_cls = ult_cls if (ult_active and ult_cls in ready) else None
    ready_ult_name = _ult_display(ready_ult_cls, spells) if ready_ult_cls else None
    stunned = sum(bool(set(x["flags"]) & HARD) for x in before)
    return ready_saves_cls, ready_saves, ready_ult_name, stunned


def detect_deaths(ctx):
    """Detects death-based mistakes (save, ult, outnumbered, again, blind, late_join, pointless_fight)."""
    tf_choice_by_death = _detect_tf_choices(ctx)
    raw = []
    matched_saves_all = set()
    prev_death_t = None
    prev_death_tfs = set()
    early_3ganks = 0

    for t, killer in ctx.my_deaths:
        cur_tfs = _tfs_covering(ctx.teamfights, t)
        if t > ctx.loser_cutoff:
            prev_death_t = t
            prev_death_tfs = cur_tfs
            continue
        before = [ctx.seen[s] for s in range(t - 6, t) if s in ctx.seen and not ctx.seen[s]["units"][ctx.idx][6]]
        if not before:
            prev_death_t = t
            prev_death_tfs = cur_tfs
            continue
        around = before[max(0, len(before) - 3)]
        me = around["units"][ctx.idx]
        near = [
            (n, u)
            for n, u in enumerate(around["units"])
            if n != ctx.idx and not u[6] and math.dist(u[1:3], me[1:3]) < NEAR
        ]
        allies = sum(1 for _, u in near if u[3] == me[3])
        enemies = sum(1 for _, u in near if u[3] != me[3])
        if t <= 600 and enemies >= 3:
            early_3ganks += 1

        # Teammates who died right beside the player seconds earlier were part of the same fight, not absent.
        dead_allies_near = len(
            {
                slot
                for dt, slot, _ in ctx.ally_deaths
                if t - 15 <= dt < t
                and any(math.dist(fr["units"][slot][1:3], fr["units"][ctx.idx][1:3]) < NEAR for fr in before)
            }
        )
        eff_allies = allies + dead_allies_near

        ready_saves_cls, ready_saves, ready_ult_name, stunned = _ready_buttons_before_death(before, ctx.spells)

        tags = []
        facts = []
        fix = []

        if t in tf_choice_by_death:
            ctags, cfacts, cfix = tf_choice_by_death[t]
            tags.extend(ctags)
            facts.extend(cfacts)
            fix.extend(cfix)

        if ready_saves and enemies >= 1:
            tags.append("save")
            matched_saves_all.update(ready_saves_cls)
            facts.append(f"Перед смертью был готов и не нажат {_join_ru(ready_saves)} (рядом врагов: {enemies})")
            fix.append(f"Прожми {_join_ru(ready_saves)} сразу при контакте, до того как поймаешь контроль.")

        if ready_ult_name and (enemies >= 2 or cur_tfs):
            tags.append("ult")
            facts.append(f"Ульт {ready_ult_name} был готов и не нажат (рядом врагов: {enemies})")
            fix.append(f"Отдай {ready_ult_name} раньше, пока не получил контроль или фокус.")

        if (enemies >= 2 and eff_allies == 0) or (enemies - eff_allies >= 3):
            tags.append("outnumbered")
            if eff_allies == 0:
                facts.append(f"Один против {enemies} врагов, рядом никого из своих (дальше блинка)")
                if "late_join" not in tags:
                    fix.append(
                        f"Не заходи в эту зону без команды: здесь тебя приняли {enemies} "
                        f"{_plural_ru(enemies, 'враг', 'врага', 'врагов')} без подстраховки."
                    )
            else:
                facts.append(f"В меньшинстве: рядом своих {eff_allies}, врагов {enemies}")
                if "late_join" not in tags:
                    fix.append(f"Не принимай драку в меньшинстве ({eff_allies + 1} против {enemies}), отойди к команде.")

        if prev_death_t is not None and t - prev_death_t <= 120 and not (cur_tfs & prev_death_tfs):
            tags.append("again")
            gap = t - prev_death_t
            facts.append(f"Повторная смерть через {gap} с после прошлой ({_tm(prev_death_t)})")
            if t in ctx.quick_bb:
                facts.append(f"Смерть сразу после выкупа ({_tm(ctx.quick_bb[t])})")
            fix.append("После смерти не возвращайся в ту же точку: смени линию или дождись команды.")

        _check_blind_death(ctx, t, killer, around, me, enemies, eff_allies, tags, facts, fix)

        prev_death_t = t
        prev_death_tfs = cur_tfs

        if not tags:
            continue

        if stunned:
            facts.append(f"В жёстком контроле {stunned} с из последних 6")

        extra_cost = []
        if "late_join" in tags or "pointless_fight" in tags:
            dc = _estimate_dead_cost(ctx, t)
            if dc:
                extra_cost.append(dc)

        in_kf = any(ctx.teamfights[i]["start"] in ctx.kf_starts for i in cur_tfs)
        died_after = [hero for dt, _, hero in ctx.ally_deaths if t < dt <= t + 15]
        lead_before = ctx.lead[min(len(ctx.lead) - 1, max(0, t // 60))] if ctx.lead else None
        lead_after = ctx.lead[min(len(ctx.lead) - 1, max(0, t // 60 + 1))] if ctx.lead else None

        raw.append(
            dict(
                kind="death",
                t=t,
                win_start=t,
                win_end=t,
                from_t=max(0, t - 10),
                until_t=min(ctx.duration or t + 3, t + 3),
                is_fight=False,
                is_range=False,
                in_key_fight=in_kf,
                tags=tags,
                title=_death_title(tags, ready_saves, ready_ult_name, enemies, eff_allies, killer),
                facts=facts,
                fix=list(dict.fromkeys(fix)),
                died_after=died_after,
                lead_before=lead_before,
                lead_after=lead_after,
                fight_gold=0,
                fight_score_text="",
                extra_cost=extra_cost,
                extra_score=600 if ("late_join" in tags or "pointless_fight" in tags) else 0,
                buildings=[],
                roshan=False,
            )
        )

    return raw, matched_saves_all, early_3ganks


def detect_lost_fights(ctx):
    """Detects lost teamfight mistakes where the player survived (miss, idle_ult)."""
    raw = []
    my_hero_healing = int(ctx.me_rep.get("hero_healing") or 0)
    for _, tf, my_d, en_d in ctx.lost_tfs:
        st, en = int(tf["start"]), int(tf["end"])
        if st > ctx.loser_cutoff:
            continue
        ps = tf["players"]
        tf_me = ps[ctx.idx]
        f_start = next((ctx.seen[s] for s in (st, st + 2, st - 2, st + 5) if s in ctx.seen), None)
        if not f_start or f_start["units"][ctx.idx][6]:
            continue
        f_end = next((ctx.seen[s] for s in (en, en - 2, en - 5) if s in ctx.seen), None)
        if f_end and f_end["units"][ctx.idx][6]:
            continue

        center = _fight_center(f_start, ps)
        if center is None:
            continue
        dist_start = math.dist(f_start["units"][ctx.idx][1:3], center)
        tf_frames = [ctx.seen[s] for s in sorted(ctx.seen) if st <= s <= en and not ctx.seen[s]["units"][ctx.idx][6]]
        if not tf_frames:
            tf_frames = [f_start]
        min_dist = min(math.dist(fr["units"][ctx.idx][1:3], center) for fr in tf_frames)
        enemy_parts = [s for s in ctx.enemy_slots if (ps[s].get("deaths") or 0) > 0 or (ps[s].get("damage") or 0) > 0]
        came_close = any(
            not fr["units"][s][6] and math.dist(fr["units"][ctx.idx][1:3], fr["units"][s][1:3]) <= 2000
            for fr in tf_frames
            for s in enemy_parts
        )

        dmg = int(tf_me.get("damage") or 0)
        heal = int(tf_me.get("healing") or 0)
        ab_uses = tf_me.get("ability_uses") or {}
        fight_gold = int(
            sum(ps[s].get("gold_delta") or 0 for s in ctx.my_slots)
            - sum(ps[s].get("gold_delta") or 0 for s in ctx.enemy_slots)
        )
        in_kf = st in ctx.kf_starts

        # miss: stayed alive far away with no impact (after 10:00 for supports, 20:00 for cores), unless split push.
        no_impact = dmg == 0 and (heal == 0 or (my_hero_healing == 0 and not ab_uses))
        took_building = any(st - 15 <= tb <= en + 60 for tb in ctx.enemy_buildings)
        if st >= ctx.miss_min_t and no_impact and dist_start > 3000 and min_dist > 2500 and not came_close and not took_building:
            tp = _tp_status(f_start)
            facts = [
                f"Команда проиграла драку {en_d}:{my_d}, ты остался жив без урона и лечения в ней",
                f"В начале драки был в {_dist_k(dist_start)} от центра файта",
            ]
            if tp == "ready":
                facts.append("ТП был готов в момент начала драки")
            elif tp == "cd":
                facts.append("ТП был на перезарядке в момент начала драки")
            fix = [
                "Следи за стяжкой врагов и подключайся заранее, если не сносишь за это время вражескую вышку."
                if tp != "ready"
                else "ТП был готов: прилетай в драку сразу, раз не забираешь за это время вражеское строение."
            ]
            raw.append(
                dict(
                    kind="fight",
                    t=st,
                    win_start=st,
                    win_end=en,
                    from_t=st,
                    until_t=en,
                    is_fight=True,
                    is_range=False,
                    in_key_fight=in_kf,
                    tags=["miss"],
                    title="Пропустил проигранную драку",
                    facts=facts,
                    fix=fix,
                    died_after=[],
                    lead_before=None,
                    lead_after=None,
                    fight_gold=fight_gold,
                    fight_score_text=f"проиграли драку {en_d}:{my_d}",
                    extra_cost=[],
                    extra_score=0,
                    buildings=[],
                    roshan=False,
                )
            )
            continue

        # idle_ult: participated and survived lost fight with active ult ready at start and never cast.
        participated = dmg > 0 or (heal > 0 and my_hero_healing > 0) or min_dist <= 1800
        ult_cls = f_start.get("ult")
        if participated and _is_active_ult(ult_cls, ctx.spells):
            ult_key, _ = _resolve_ability(ult_cls, ctx.spells)
            start_state = (f_start["buttons"].get(ult_cls) or [None])[0]
            states_during = [(fr["buttons"].get(ult_cls) or [None])[0] for fr in tf_frames if ult_cls in fr["buttons"]]
            if (
                start_state == "possible"
                and ult_key not in ab_uses
                and "cd" not in states_during
                and states_during.count("possible") >= 2
            ):
                uname = _ult_display(ult_cls, ctx.spells)
                raw.append(
                    dict(
                        kind="fight",
                        t=st,
                        win_start=st,
                        win_end=en,
                        from_t=st,
                        until_t=en,
                        is_fight=True,
                        is_range=False,
                        in_key_fight=in_kf,
                        tags=["idle_ult"],
                        title=f"Не нажал {uname} в проигранной драке",
                        facts=[
                            f"Команда проиграла драку {en_d}:{my_d}, ты участвовал (урон {_fmt_int(dmg)}) и выжил",
                            f"Ульт {uname} был готов к началу драки и так и не пошёл на перезарядку",
                        ],
                        fix=[f"Не придерживай {uname} в ключевой драке: отдай его по первому фокусу или контр-инициации."],
                        died_after=[],
                        lead_before=None,
                        lead_after=None,
                        fight_gold=fight_gold,
                        fight_score_text=f"проиграли драку {en_d}:{my_d}",
                        extra_cost=[],
                        extra_score=0,
                        buildings=[],
                        roshan=False,
                    )
                )
    return raw


def detect_no_convert(ctx):
    """Detects unconverted won teamfights (>= 15:00, 3+ kills, diff >= 2, no tower/Roshan in 60 s; max 2)."""
    no_conv_candidates = []
    for _, tf, my_d, en_d in ctx.won_tfs:
        st, en = int(tf["start"]), int(tf["end"])
        if st < 900 or st > ctx.loser_cutoff or (ctx.duration and en + 60 > ctx.duration):
            continue
        f_en = next((ctx.seen[s] for s in (en, en - 2, en - 5, st) if s in ctx.seen), None)
        if f_en and f_en["units"][ctx.idx][6]:
            continue
        if any(st <= tb <= en + 60 for tb in ctx.enemy_buildings):
            continue
        if any(st <= tr <= en + 60 for tr in ctx.own_roshans):
            continue
        no_conv_candidates.append((en_d - my_d, en_d, st, en, my_d))
    no_conv_candidates.sort(key=lambda x: (-x[0], -x[1], -x[2]))
    raw = []
    for diff_k, en_d, st, en, my_d in no_conv_candidates[:2]:
        raw.append(
            dict(
                kind="macro",
                t=en,
                win_start=st,
                win_end=en,
                from_t=st,
                until_t=en,
                is_fight=True,
                is_range=True,
                in_key_fight=False,
                tags=["no_convert"],
                title="Не дожали после файта (командное решение)",
                facts=[
                    f"Выиграли драку {en_d}:{my_d}, ты выжил, но за минуту после неё команда не забрала ни вышку, ни Рошана"
                ],
                fix=["После выигранного файта сразу зови команду на ближайшую вышку или Рошана, не уходи в лес."],
                died_after=[],
                lead_before=None,
                lead_after=None,
                fight_gold=0,
                fight_score_text="",
                extra_cost=["упущенное окно на вышку или Рошана"],
                extra_score=50 * diff_k,
                buildings=[],
                roshan=False,
            )
        )
    return raw


def detect_base_falls(ctx):
    """Detects own T3/rax/fort losses while the player was alive far away without trading a building."""
    base_hits = []
    for tb, bk in ctx.base_falls:
        f_b = next((ctx.seen[s] for s in (tb, tb - 1, tb - 2) if s in ctx.seen), None)
        if not f_b or f_b["units"][ctx.idx][6]:
            continue
        bp = _building_pos(bk) or ctx.own_base
        dist_b = math.dist(f_b["units"][ctx.idx][1:3], bp)
        if dist_b <= 5000:
            continue
        if any(tb - 60 <= et <= tb + 60 for et in ctx.enemy_buildings):
            continue
        base_hits.append((tb, bk, dist_b))

    # Group nearby base falls (within 60 s) into one siege mistake.
    grouped_base = []
    for hit in base_hits:
        if grouped_base and hit[0] - grouped_base[-1][-1][0] <= 60:
            grouped_base[-1].append(hit)
        else:
            grouped_base.append([hit])
    raw = []
    for grp in grouped_base:
        t0, t1 = grp[0][0], grp[-1][0]
        bkeys = [bk for _, bk, _ in grp]
        max_d = max(d for _, _, d in grp)
        raw.append(
            dict(
                kind="macro",
                t=t0,
                win_start=t0,
                win_end=t1,
                from_t=max(0, t0 - 10),
                until_t=max(t1, t0 + 10),
                is_fight=False,
                is_range=t1 > t0,
                in_key_fight=False,
                tags=["base"],
                title="Базу ломали без тебя",
                facts=[
                    f"Пока ты был жив в {_dist_k(max_d)} от базы и не сносил вражеское строение, команда потеряла {_describe_buildings(bkeys)}"
                ],
                fix=["Когда враги заходят на хайграунд, возвращайся на защиту базы, если не успеваешь разменять их сторону или трон."],
                died_after=[],
                lead_before=None,
                lead_after=None,
                fight_gold=0,
                fight_score_text="",
                extra_cost=[],
                extra_score=1200,
                buildings=[],
                roshan=False,
            )
        )
    return raw


def detect_farm_gaps(ctx):
    """Detects 3+ minute farm droughts for farming cores between 10:00 and 35:00."""
    if not (ctx.is_farming_core and ctx.low_lh_mins and len(ctx.me_lh) > 13):
        return []
    hi = min(35, len(ctx.me_lh) - 1)
    my_lpm = (ctx.me_lh[hi] - ctx.me_lh[10]) / max(1, hi - 10)
    en_cores = _enemy_core_slots(ctx, hi)
    en_lpm = (
        max((ctx.m_players[s]["lh_t"][hi] - ctx.m_players[s]["lh_t"][10]) / max(1, hi - 10) for s in en_cores)
        if en_cores
        else 0.0
    )
    td_t = ctx.me_m.get("tower_damage_t") or []
    my_ka_times = [
        int(e["time"])
        for e in (*(ctx.me_m.get("kills_log") or []), *(ctx.me_m.get("assists_log") or []))
        if isinstance(e.get("time"), (int, float))
    ]
    if my_lpm < 3.0:
        return []

    qual = []
    for mn in sorted(ctx.low_lh_mins):
        s0, s1 = mn * 60, (mn + 1) * 60
        if s0 >= ctx.loser_cutoff:
            continue
        samples = [ctx.seen[s] for s in range(s0, s1, 10) if s in ctx.seen]
        if not samples:
            continue
        alive_s = [fr for fr in samples if not fr["units"][ctx.idx][6]]
        if len(alive_s) < len(samples) * 0.6:
            continue
        if any(tf["start"] < s1 and tf["end"] > s0 for tf in ctx.teamfights):
            continue
        if len(td_t) > mn + 1 and (td_t[mn + 1] - td_t[mn]) > 0:
            continue
        if any(s0 - 10 <= kt <= s1 + 10 for kt in my_ka_times):
            continue
        if any(
            s0 <= edt <= s1
            and any(math.dist(fr["units"][es][1:3], fr["units"][ctx.idx][1:3]) <= 1800 for fr in alive_s)
            for edt, es in ctx.enemy_deaths_all
        ):
            continue
        qual.append(mn)

    # Group contiguous minutes into runs of >= 3.
    runs = []
    for mn in qual:
        if runs and mn == runs[-1][-1] + 1:
            runs[-1].append(mn)
        else:
            runs.append([mn])

    raw = []
    for run in runs:
        if len(run) < 3:
            continue
        m0, m1 = run[0], run[-1]
        mins = len(run)
        total_lh = int(ctx.me_lh[m1 + 1] - ctx.me_lh[m0])
        pts = [
            ctx.seen[s]["units"][ctx.idx][1:3]
            for s in range(m0 * 60, (m1 + 1) * 60, 10)
            if s in ctx.seen and not ctx.seen[s]["units"][ctx.idx][6]
        ]
        activity = ""
        if len(pts) >= 4:
            steps = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
            moved = sum(steps)
            spread = max(math.dist(pts[0], p) for p in pts)
            if moved >= mins * 2500 and spread >= 3500:
                activity = "По повтору в эти минуты в основном бегал по карте без фарма"
            elif sum(1 for d in steps if d < 300) >= len(steps) * 0.6:
                activity = "По повтору в эти минуты почти стоял на месте"
        en_part = f", у вражеского кора {en_lpm:.1f}" if en_lpm > 0 else ""
        facts = [
            f"За {mins} {_plural_ru(mins, 'минуту', 'минуты', 'минут')} {total_lh} "
            f"{_plural_ru(total_lh, 'крип', 'крипа', 'крипов')} без драк и пуша, "
            f"в среднем у тебя {my_lpm:.1f} в минуту{en_part}"
        ]
        if activity:
            facts.append(activity)
        raw.append(
            dict(
                kind="macro",
                t=m0 * 60,
                win_start=m0 * 60,
                win_end=(m1 + 1) * 60,
                from_t=m0 * 60,
                until_t=(m1 + 1) * 60,
                is_fight=False,
                is_range=True,
                in_key_fight=False,
                tags=["farm_gap"],
                title="Просел по фарму",
                facts=facts,
                fix=["Не трать несколько минут впустую на беготню без цели: если драки нет, добирай ближайшие пачки и лес."],
                died_after=[],
                lead_before=None,
                lead_after=None,
                fight_gold=0,
                fight_score_text="",
                extra_cost=[f"простой {mins} {_plural_ru(mins, 'минуту', 'минуты', 'минут')}"],
                extra_score=900 + mins * 200,
                buildings=[],
                roshan=False,
            )
        )
    return raw


def detect_lane(ctx, early_3ganks):
    """Detects lost laning CS at 10:00 for farming cores unless repeatedly ganked by 3+."""
    if not (ctx.is_farming_core and ctx.duration >= 600 and len(ctx.me_lh) > 10 and early_3ganks < 2):
        return []
    my_lh10 = int(ctx.me_lh[10])
    en_cores = _enemy_core_slots(ctx, 10)
    my_lane = ctx.me_m.get("lane")
    my_role = ctx.me_m.get("lane_role")
    opp = []
    if my_lane in (1, 2, 3):
        opp = [s for s in en_cores if ctx.m_players[s].get("lane") == my_lane]
    if not opp and my_role in (1, 2, 3):
        opp = [s for s in en_cores if ctx.m_players[s].get("lane_role") == my_role]
    if not opp:
        return []
    best_opp = max(opp, key=lambda s: int(ctx.m_players[s]["lh_t"][10]))
    opp_lh10 = int(ctx.m_players[best_opp]["lh_t"][10])
    if not (opp_lh10 >= 25 and my_lh10 < 0.70 * opp_lh10 and opp_lh10 - my_lh10 >= 12):
        return []
    opp_hero = ctx.players[best_opp]["hero"]
    diff = opp_lh10 - my_lh10
    facts = [
        f"К 10:00 у тебя {my_lh10} {_plural_ru(my_lh10, 'крип', 'крипа', 'крипов')} "
        f"против {opp_lh10} у {opp_hero} на той же линии"
    ]
    if early_3ganks == 1:
        facts.append("До 10:00 один раз убили втроём или больше")
    return [
        dict(
            kind="macro",
            t=600,
            win_start=0,
            win_end=600,
            from_t=0,
            until_t=600,
            is_fight=False,
            is_range=True,
            in_key_fight=False,
            tags=["lane"],
            title="Проиграл фарм на линии",
            facts=facts,
            fix=["На тяжёлой линии не стой под разменами впустую: подтягивай пачку агром крипов и уходи в ближайший лес."],
            died_after=[],
            lead_before=None,
            lead_after=None,
            fight_gold=0,
            fight_score_text="",
            extra_cost=[f"отставание на {diff} {_plural_ru(diff, 'крип', 'крипа', 'крипов')} к 10:00"],
            extra_score=1000 + diff * 30,
            buildings=[],
            roshan=False,
        )
    ]


def detect_ward_gaps(ctx):
    """Detects 8+ minute observer ward gaps for supports while mostly alive."""
    raw = []
    for a, b in ctx.ward_gaps:
        samples = [ctx.seen[s] for s in range(a, b + 1, 30) if s in ctx.seen]
        if samples and sum(1 for fr in samples if not fr["units"][ctx.idx][6]) < len(samples) * 0.6:
            continue
        mins = int(round((b - a) / 60.0))
        raw.append(
            dict(
                kind="macro",
                t=a,
                win_start=a,
                win_end=b,
                from_t=a,
                until_t=b,
                is_fight=False,
                is_range=True,
                in_key_fight=False,
                tags=["wards"],
                title="Долго без обзора",
                facts=[
                    f"С {_tm(a)} до {_tm(b)} ({mins} мин) команда не поставила ни одного Observer Ward, при этом ты большую часть времени был жив"
                ],
                fix=["Выкупай Observer Ward по откату и ставь обзор под зону фарма коров или следующий объект."],
                died_after=[],
                lead_before=None,
                lead_after=None,
                fight_gold=0,
                fight_score_text="",
                extra_cost=[f"{mins} мин без новых вардов"],
                extra_score=800 + mins * 60,
                buildings=[],
                roshan=False,
            )
        )
    return raw
