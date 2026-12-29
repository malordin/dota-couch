/** Verdict scoring: empty deaths, feeder penalty, tanking per life, and alone reason gating. Run: bun tests/verdict.ts */
import assert from "node:assert/strict";
import type { Player, Report } from "../web/lib/api";
import { parseReview } from "../web/lib/review";
import { deathChips, emptyDeaths, rate } from "../web/lib/verdict";

function player(overrides: Partial<Player> & { hero: string; unit: string; ally: boolean }): Player {
  return {
    kills: 5,
    deaths: 5,
    assists: 10,
    hero_damage: 15000,
    tower_damage: 1500,
    net_worth: 14000,
    gold_per_min: 450,
    last_hits: 150,
    me: false,
    dead: [],
    buybacks: [],
    quick: [],
    losses: [],
    obs_placed: 2,
    sen_placed: 2,
    observer_kills: 1,
    sentry_kills: 1,
    camps_stacked: 1,
    stuns: 25,
    hero_healing: 0,
    damage_taken: 18000,
    fight_damage: 6000,
    fight_healing: 0,
    fight_casts: 20,
    fight_kills: 2,
    fights_in: 6,
    ...overrides,
  };
}

// 1. Empty-death rule: no teammate in [t-15, t) AND no enemy in [t-15, t+15].
const p0 = player({ hero: "Carry", unit: "npc_dota_hero_luna", ally: true, me: true, net_worth: 22000, deaths: 2, dead: [[100, "E0"], [300, "E0"]] });
const p1 = player({ hero: "Mid", unit: "npc_dota_hero_invoker", ally: true, net_worth: 20000, deaths: 2, dead: [[110, "E0"], [500, "E0"]] });
const p2 = player({ hero: "Off", unit: "npc_dota_hero_mars", ally: true, net_worth: 17000, deaths: 3, dead: [[700, "E0"], [900, "E0"], [1100, "E0"]] });
const p3 = player({ hero: "Sup", unit: "npc_dota_hero_crystal_maiden", ally: true, net_worth: 9500, deaths: 4, obs_placed: 12, sen_placed: 10, observer_kills: 4, dead: [[305, "E0"], [1300, "E0"], [1500, "E0"], [1700, "E0"]] });
// Feeder support: 18 deaths, 10 empty deaths, high damage taken and casts.
const feederTimes: [number, string][] = [
  [200, "E0"], [260, "E0"], [360, "E0"], [420, "E0"], [560, "E0"], [620, "E0"],
  [760, "E0"], [820, "E0"], [960, "E0"], [1020, "E0"],
  // 8 non-empty deaths near enemy deaths at 2000..2700
  [2000, "E0"], [2100, "E0"], [2200, "E0"], [2300, "E0"], [2400, "E0"], [2500, "E0"], [2600, "E0"], [2700, "E0"],
];
const p4 = player({
  hero: "Feeder",
  unit: "npc_dota_hero_primal_beast",
  ally: true,
  net_worth: 8000,
  kills: 3,
  deaths: 18,
  assists: 8,
  damage_taken: 42000,
  fight_casts: 95,
  stuns: 55,
  fights_in: 10,
  obs_placed: 2,
  dead: feederTimes,
});
const enemyDead: [number, string][] = [
  [105, "Carry"], // cancels empty death at 100 and 110
  [2005, "Carry"], [2105, "Carry"], [2205, "Carry"], [2305, "Carry"],
  [2405, "Carry"], [2505, "Carry"], [2605, "Carry"], [2705, "Carry"],
];
const enemies = Array.from({ length: 5 }, (_, i) =>
  player({ hero: `E${i}`, unit: "npc_dota_hero_axe", ally: false, dead: i === 0 ? enemyDead : [] }),
);
const D: Report = {
  id: 1,
  start: 1000,
  duration: 2800,
  player: 0,
  team: 2,
  won: false,
  score: [15, 29],
  lead: [0],
  swings: [],
  players: [p0, p1, p2, p3, p4, ...enemies],
  parsed: true,
  fights: Array.from({ length: 12 }, (_, i) => [i * 200, i * 200 + 30]),
};

// p0 died at 100 (enemy died at 105 -> NOT empty) and 300 (nobody in [285,300), no enemy in [285,315] -> empty).
assert.deepEqual(emptyDeaths(D, 0), [300]);
// p3 died at 305 (teammate p0 died at 300 in [290, 305) -> NOT empty), plus 1300, 1500, 1700 -> 3 empty.
assert.deepEqual(emptyDeaths(D, 3), [1300, 1500, 1700]);
// Feeder has 10 empty deaths.
assert.equal(emptyDeaths(D, 4).length, 10);

// 2. Without alone data: feeder ranks clearly last, death & empty reasons first, NO "один против" line.
const withoutAlone = rate(D, true, null);
const feeder = withoutAlone.at(-1)!;
assert.equal(feeder.slot, 4, `feeder must rank last, got ${withoutAlone.map((r) => [r.p.hero, r.score])}`);
assert.ok(feeder.score < 80, `feeder must be well below 80, got ${feeder.score}`);
assert.ok(feeder.bad[0].includes("умер 18 раз: это 18 из 29 смертей команды"), feeder.bad[0]);
assert.ok(feeder.bad[1].includes("10 раз умер первым и впустую: враги никого не потеряли"), feeder.bad[1]);
assert.ok(!feeder.bad.some((b) => b.includes("один против")), "no alone line without alone data");
assert.equal(feeder.alone, null);
assert.equal(feeder.deathFlag, true);

// 3. With alone data: "один против" line appears for feeder (and score is unchanged).
const withAlone = rate(D, true, { "0": [300], "1": [], "2": [700], "3": [1300], "4": [200, 260, 360, 420, 560, 620, 760, 820] });
const feederWithAlone = withAlone.at(-1)!;
assert.equal(feederWithAlone.slot, 4);
assert.equal(feederWithAlone.score, feeder.score, "alone data only adds reason, does not change score");
assert.ok(feederWithAlone.bad[2].includes("8 раз один против двоих и больше, своих рядом не было"), feederWithAlone.bad.join(" | "));
assert.equal(feederWithAlone.alone?.length, 8);

// 4. parseReview extracts ОШИБКА ММ:СС. without leaking into paragraphs/fights/moments/exercise.
const parsed = parseReview(
  [
    "Проиграли из-за двух смертей без кнопок.",
    "ФАЙТ 20:00-20:40. Хороший файт.",
    "0:00-15:00. Ровные линии.",
    "ОШИБКА 35:50. Нажми Eul сразу при выходе из тумана.",
    "ОШИБКА 12:02. Не заходи сюда без обзора.",
    "Следи за позицией без команды.",
  ].join("\n\n"),
);
assert.deepEqual(parsed.paragraphs, ["Проиграли из-за двух смертей без кнопок."]);
assert.equal(parsed.fights.length, 1);
assert.equal(parsed.moments.length, 1);
assert.equal(parsed.mistakes.length, 2);
assert.equal(parsed.mistakes[0].t, 35 * 60 + 50);
assert.equal(parsed.mistakes[0].time, "35:50");
assert.equal(parsed.mistakes[0].text, "Нажми Eul сразу при выходе из тумана.");
assert.equal(parsed.mistakes[1].t, 12 * 60 + 2);
assert.equal(parsed.exercise, "Следи за позицией без команды.");

// Lessons and topics of the teaching review are told apart from the verdict and the key fights.
const taught = parseReview(
  [
    "Проиграли линию.",
    "УРОК. Стан бери на 2 уровне.",
    "ПИКИ. Магнуса взяли раньше.",
    "ЛИНИЯ: 37 против 52.",
    "КАРТА. Бей вышку.",
    "ОШИБКА 34:18. Ушёл в лес.",
    "ФАЙТ 20:00-20:40. Хороший файт.",
  ].join("\n\n"),
);
assert.deepEqual(taught.paragraphs, ["Проиграли линию."]);
assert.deepEqual(taught.lessons, ["Стан бери на 2 уровне."]);
assert.deepEqual(taught.topics.map((t) => t.title), ["Пики", "Линия", "Карта: что делать после линии"]);
assert.equal(taught.topics[1].text, "37 против 52.");
assert.equal(taught.mistakes.length, 1);
assert.equal(taught.exercise, "");

// Old reviews without ОШИБКА keep working.
const oldParsed = parseReview("Выиграли.\n\n10:00-15:00. Снесли вышки.\n\nДержи темп.");
assert.equal(oldParsed.mistakes.length, 0);
assert.equal(oldParsed.exercise, "Держи темп.");

// 5. Zero deaths says "ни разу не умер", low-death bonus says "мало смертей", and deathChips deduplicates timings.
const zeroDeathCarry = player({
  hero: "ZeroDeath",
  unit: "npc_dota_hero_obsidian_destroyer",
  ally: true,
  me: true,
  net_worth: 26000,
  kills: 12,
  deaths: 0,
  assists: 10,
  dead: [],
});
const DZero: Report = {
  ...D,
  players: [zeroDeathCarry, p1, p2, p3, p4, ...enemies],
};
const ratedZero = rate(DZero, true, null);
const od = ratedZero.find((r) => r.slot === 0)!;
assert.ok(od.good.includes("ни разу не умер"), `expected "ни разу не умер", got ${od.good.join(" | ")}`);
assert.ok(!od.good.some((g) => g.includes("умер всего 0")), od.good.join(" | "));
assert.ok(
  od.penalties.some(([what, pts]) => what === "мало смертей" && pts < 0),
  `expected negative penalty for "мало смертей", got ${JSON.stringify(od.penalties)}`,
);
const feederZero = ratedZero.find((r) => r.slot === 4)!;
assert.ok(
  feederZero.penalties.some(([what, pts]) => what === "смерти" && pts > 0),
  `expected positive penalty for "смерти", got ${JSON.stringify(feederZero.penalties)}`,
);
// Non-zero low deaths keeps "умер всего N раза".
const p0Low = withoutAlone.find((r) => r.slot === 0)!;
assert.ok(p0Low.good.includes("умер всего 2 раза"), p0Low.good.join(" | "));
// deathChips merges overlapping empty + alone timestamps without duplicates.
assert.deepEqual(deathChips([300, 100, 200], [200, 400]), [
  { t: 100, empty: true, alone: false },
  { t: 200, empty: true, alone: true },
  { t: 300, empty: true, alone: false },
  { t: 400, empty: false, alone: true },
]);
assert.deepEqual(deathChips([100], null), [{ t: 100, empty: true, alone: false }]);

console.log("OK: verdict");
