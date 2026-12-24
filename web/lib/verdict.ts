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
    values: [(p) => (p.hero_healing ?? 0) * 3 + (p.damage_taken ?? 0) * 0.3],
    say: (p) => `вылечил ${fmt(p.hero_healing ?? 0)}, принял на себя ${fmt(p.damage_taken ?? 0)}`,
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
};

const times = (n: number) => `${n} ${plural(n, "раз", "раза", "раз")}`;

/** One team, best first. Everything is measured against the average teammate. */
export function rate(D: Report, ally: boolean): Rating[] {
  const team = D.players.map((p, slot) => ({ p, slot })).filter((x) => x.p.ally === ally);
  const total = (f: (p: Player) => number) => team.reduce((sum, x) => sum + f(x.p), 0);
  const totals = CATEGORIES.map((c) => c.values.map(total));
  const deaths = total((p) => p.deaths) / team.length;
  const kills = total((p) => p.fight_kills ?? 0);
  const damage = total((p) => p.fight_damage ?? 0);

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
      const dying = deaths ? (role === "core" ? 30 : 15) * (p.deaths / deaths - 1) : 0;
      penalties.push(["смерти", dying]);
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
      const counted = CATEGORIES.map((_, i) => i).filter((i) => CATEGORIES[i].weight[role] && totals[i][0]);
      const good = counted
        .filter((i) => relative[i] >= 1.15)
        .sort((a, b) => parts[b] - parts[a])
        .slice(0, 3)
        .map(phrase);
      if (deaths && p.deaths < deaths * 0.7) good.push(`умер всего ${times(p.deaths)}`);
      const bad = counted
        .filter((i) => ["fight", "join", "damage", "farm", "vision"].includes(CATEGORIES[i].id) && relative[i] <= 0.75)
        .sort((a, b) => CATEGORIES[b].weight[role] * (1 - relative[b]) - CATEGORIES[a].weight[role] * (1 - relative[a]))
        .slice(0, 3)
        .map(phrase);
      if (deaths && p.deaths > deaths * 1.2) bad.unshift(`умер ${times(p.deaths)}, больше среднего по команде`);
      if (vulture)
        bad.unshift(
          `забрал ${Math.round(100 * taken)}% убийств в драках, а урона там нанёс ${Math.round(100 * dealt)}%: добивал`,
        );
      if (wasted)
        bad.unshift(
          odd.map(([name, , why]) => name + (why ? ": " + why : "")).join("; ") + ` (${fmt(wasted)} золота впустую)`,
        );

      const score = Math.round(parts.reduce((a, b) => a + b, 0) - penalties.reduce((sum, [, x]) => sum + x, 0));
      return { slot, p, role, score, parts, penalties, good, bad };
    })
    .sort((a, b) => b.score - a.score);
}
