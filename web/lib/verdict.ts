/** Who carried and who threw, from the numbers of the match. A heuristic: it can't see calls or positioning. */
import type { Player, Report } from "./api";
import { fmt, plural } from "./format";

type Role = "core" | "support";
type Category = {
  id: string;
  name: string;
  color: string;
  /** Weight for a core and for a support. */
  weight: Record<Role, number>;
  /** One or several numbers; each is compared with the team average and the results are averaged. */
  values: ((p: Player) => number)[];
  say: (p: Player, share: number, fights: number) => string;
};

export type AloneMap = Record<string, number[]>;
export type DeathChip = { t: number; empty: boolean; alone: boolean };

/** Deduplicates empty and solo-outnumbered death timestamps into one sorted list. */
export function deathChips(empty: number[], alone: number[] | null): DeathChip[] {
  const emptySet = new Set(empty);
  const aloneSet = new Set(alone ?? []);
  return [...new Set([...emptySet, ...aloneSet])]
    .sort((a, b) => a - b)
    .map((t) => ({ t, empty: emptySet.has(t), alone: aloneSet.has(t) }));
}

/** Their ultimate exists to take the last hit, so many kills for little damage is their job. */
const FINISHERS = /_(axe|necrolyte|lion|lina)$/;

const fought = (p: Player) => (p.fight_damage ?? 0) + (p.fight_healing ?? 0);
const wastedGold = (p: Player) => (p.odd_items ?? []).reduce((sum, [, gold]) => sum + gold, 0);

/** What you do inside fights weighs the most; farm and buildings are asked of cores, vision of supports. */
export const CATEGORIES: Category[] = [
  {
    id: "fight",
    name: "Дела в драках",
    color: "var(--cat-fight)",
    weight: { core: 30, support: 35 },
    values: [(p) => p.fights_in ?? 0, fought, (p) => p.fight_casts ?? 0],
    say: (p, _, fights) => `урон и лечение в драках ${fmt(fought(p))}, участвовал в ${p.fights_in ?? 0} из ${fights}`,
  },
  {
    id: "join",
    name: "Участие в убийствах",
    color: "var(--cat-join)",
    weight: { core: 15, support: 20 },
    values: [(p) => p.kills + p.assists],
    say: (p) => `убийств ${p.kills}, помощи ${p.assists}`,
  },
  {
    id: "damage",
    name: "Урон за игру",
    color: "var(--cat-damage)",
    weight: { core: 15, support: 0 },
    values: [(p) => p.hero_damage],
    say: (p, share) => `урон ${fmt(p.hero_damage)}, ${share}% команды`,
  },
  {
    id: "farm",
    name: "Фарм",
    color: "var(--cat-farm)",
    weight: { core: 15, support: 0 },
    // Gold sunk into items that don't work on the hero is not strength.
    values: [(p) => p.net_worth - wastedGold(p)],
    say: (p) =>
      wastedGold(p) ? `полезная ценность ${fmt(p.net_worth - wastedGold(p))}` : `ценность ${fmt(p.net_worth)}`,
  },
  {
    id: "push",
    name: "Постройки",
    color: "var(--cat-push)",
    weight: { core: 15, support: 0 },
    values: [(p) => p.tower_damage],
    say: (p) => `${fmt(p.tower_damage)} урона по постройкам`,
  },
  {
    id: "vision",
    name: "Варды и стаки",
    color: "var(--cat-vision)",
    weight: { core: 0, support: 25 },
    values: [
      (p) =>
        (p.obs_placed ?? 0) +
        (p.sen_placed ?? 0) * 0.5 +
        (p.observer_kills ?? 0) * 2 +
        (p.sentry_kills ?? 0) +
        (p.camps_stacked ?? 0) * 0.5,
    ],
    say: (p) =>
      `вардов ${(p.obs_placed ?? 0) + (p.sen_placed ?? 0)}, снял ${(p.observer_kills ?? 0) + (p.sentry_kills ?? 0)}, стаков ${p.camps_stacked ?? 0}`,
  },
  {
    id: "stuns",
    name: "Станы",
    color: "var(--cat-stuns)",
    weight: { core: 5, support: 10 },
    values: [(p) => p.stuns ?? 0],
    say: (p) => `${Math.round(p.stuns ?? 0)} с станов`,
  },
  {
    id: "save",
    name: "Лечение и танк",
    color: "var(--cat-save)",
    weight: { core: 5, support: 10 },
    // Divide damage taken by lives so dying repeatedly does not earn points.
    values: [(p) => p.hero_healing ?? 0, (p) => (p.damage_taken ?? 0) / (p.deaths + 1)],
    say: (p) => {
      const perLife = Math.round((p.damage_taken ?? 0) / (p.deaths + 1));
      const heal = p.hero_healing ?? 0;
      return heal ? `вылечил ${fmt(heal)}, впитал ${fmt(perLife)} за жизнь` : `впитал ${fmt(perLife)} урона за жизнь`;
    },
  },
];

export type Rating = {
  slot: number;
  p: Player;
  role: Role;
  score: number;
  /** Points per category, in the order of CATEGORIES. */
  parts: number[];
  /** [what for, points] */
  penalties: [string, number][];
  good: string[];
  bad: string[];
  /** Empty death times computed from the report. */
  empty: number[];
  /** Solo outnumbered death times from the replay, or null if unavailable. */
  alone: number[] | null;
  /** True when any death reason was added to bad. */
  deathFlag: boolean;
};

const times = (n: number) => `${n} ${plural(n, "раз", "раза", "раз")}`;

/** Death times where no teammate died in [t-15, t) and no enemy died in [t-15, t+15]. */
export function emptyDeaths(D: Report, slot: number): number[] {
  const hero = D.players[slot];
  if (!hero) return [];
  const ally = D.players.filter((p) => p.ally === hero.ally).flatMap((p) => p.dead.map(([t]) => t));
  const enemy = D.players.filter((p) => p.ally !== hero.ally).flatMap((p) => p.dead.map(([t]) => t));
  return hero.dead
    .map(([t]) => t)
    .filter((t) => !ally.some((u) => u >= t - 15 && u < t) && !enemy.some((v) => v >= t - 15 && v <= t + 15))
    .sort((a, b) => a - b);
}

/** One team, best first. Everything is measured against the average teammate. */
export function rate(D: Report, ally: boolean, aloneMap?: AloneMap | null): Rating[] {
  const team = D.players.map((p, slot) => ({ p, slot })).filter((x) => x.p.ally === ally);
  const total = (f: (p: Player) => number) => team.reduce((sum, x) => sum + f(x.p), 0);
  const totals = CATEGORIES.map((c) => c.values.map(total));
  const totalDeaths = total((p) => p.deaths);
  const deaths = totalDeaths / team.length;
  const kills = total((p) => p.fight_kills ?? 0);
  const damage = total((p) => p.fight_damage ?? 0);
  const emptyBySlot = new Map(team.map(({ slot }) => [slot, emptyDeaths(D, slot)]));
  const avgEmpty = [...emptyBySlot.values()].reduce((sum, list) => sum + list.length, 0) / team.length;
  const hasAlone = Boolean(aloneMap);
  const avgAlone = hasAlone
    ? team.reduce((sum, x) => sum + (aloneMap![String(x.slot)]?.length ?? 0), 0) / team.length
    : 0;

  return team
    .map(({ p, slot }) => {
      // The two poorest heroes of a team are its supports.
      const role: Role = team.filter((x) => x.p.net_worth < p.net_worth).length < 2 ? "support" : "core";
      // Capped, so that one category alone (all the wards, say) can't decide the verdict.
      const relative = CATEGORIES.map((c, i) => {
        const each = c.values.map((value, n) => (totals[i][n] ? Math.min(2, (value(p) * team.length) / totals[i][n]) : 0));
        return each.reduce((a, b) => a + b, 0) / each.length;
      });
      const parts = CATEGORIES.map((c, i) => c.weight[role] * relative[i]);

      const penalties: [string, number][] = [];
      // A core's death costs the team more than a support's.
      const dying = deaths ? (role === "core" ? 30 : 20) * (p.deaths / deaths - 1) : 0;
      penalties.push([dying < 0 ? "мало смертей" : "смерти", dying]);
      const empty = emptyBySlot.get(slot) ?? [];
      const emptyPen = 3 * Math.max(0, empty.length - avgEmpty);
      if (emptyPen > 0) penalties.push(["пустые смерти", emptyPen]);
      const odd = p.odd_items ?? [];
      const wasted = wastedGold(p);
      if (wasted) penalties.push(["сборку", Math.min(35, (50 * wasted) / Math.max(1, p.net_worth))]);
      const taken = kills ? (p.fight_kills ?? 0) / kills : 0;
      const dealt = damage ? (p.fight_damage ?? 0) / damage : 0;
      const vulture = !FINISHERS.test(p.unit) && (p.fight_kills ?? 0) >= 5 && taken > dealt * 1.7;
      if (vulture) penalties.push(["добивание", 10]);

      const phrase = (i: number) => {
        const all = totals[i][0];
        return CATEGORIES[i].say(p, all ? Math.round((100 * CATEGORIES[i].values[0](p)) / all) : 0, D.fights.length);
      };
      // Blame and praise only what the role is there for.
      const counted = CATEGORIES.map((_, i) => i).filter((i) => CATEGORIES[i].weight[role] && totals[i].some((t) => t > 0));
      const good = counted
        .filter((i) => relative[i] >= 1.15)
        .sort((a, b) => parts[b] - parts[a])
        .slice(0, 3)
        .map(phrase);
      if (deaths && p.deaths < deaths * 0.7)
        good.push(p.deaths === 0 ? "ни разу не умер" : `умер всего ${times(p.deaths)}`);
      const bad = counted
        .filter((i) => ["fight", "join", "damage", "farm", "vision"].includes(CATEGORIES[i].id) && relative[i] <= 0.75)
        .sort((a, b) => CATEGORIES[b].weight[role] * (1 - relative[b]) - CATEGORIES[a].weight[role] * (1 - relative[a]))
        .slice(0, 3)
        .map(phrase);
      if (vulture)
        bad.unshift(
          `забрал ${Math.round(100 * taken)}% убийств в драках, а урона там нанёс ${Math.round(100 * dealt)}%: добивал`,
        );
      if (wasted)
        bad.unshift(
          odd.map(([name, , why]) => name + (why ? ": " + why : "")).join("; ") + ` (${fmt(wasted)} золота впустую)`,
        );

      const alone = hasAlone ? (aloneMap![String(slot)] ?? []) : null;
      const deathReasons: string[] = [];
      if (deaths && p.deaths > deaths * 1.2)
        deathReasons.push(
          `умер ${times(p.deaths)}: это ${p.deaths} из ${totalDeaths} ${plural(totalDeaths, "смерти", "смертей", "смертей")} команды`,
        );
      if (empty.length >= 4 && empty.length > avgEmpty * 1.5)
        deathReasons.push(`${times(empty.length)} умер первым и впустую: враги никого не потеряли`);
      if (alone && alone.length >= 4 && alone.length > avgAlone * 1.5)
        deathReasons.push(`${times(alone.length)} один против двоих и больше, своих рядом не было`);
      if (deathReasons.length) bad.unshift(...deathReasons);

      const score = Math.round(parts.reduce((a, b) => a + b, 0) - penalties.reduce((sum, [, x]) => sum + x, 0));
      return { slot, p, role, score, parts, penalties, good, bad, empty, alone, deathFlag: deathReasons.length > 0 };
    })
    .sort((a, b) => b.score - a.score);
}
