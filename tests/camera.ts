/** Replay camera framing, cluster selection and event filtering. Run: bun tests/camera.ts */
import assert from "node:assert/strict";
import type { Cast, Report, Window } from "../web/lib/api";
import { deathKey, dynamicView, framing, moments } from "../web/lib/fight";
import { carries, label, moveText } from "../web/lib/replay";

function makePlayer(i: number, dead: [number, string][] = []) {
  return {
    hero: `Hero${i}`,
    unit: `npc_dota_hero_hero${i}`,
    kills: 0,
    deaths: dead.length,
    assists: 0,
    hero_damage: 0,
    tower_damage: 0,
    net_worth: 1000,
    gold_per_min: 400,
    last_hits: 50,
    ally: i < 5,
    me: i === 0,
    dead,
    buybacks: [],
    quick: [],
    losses: [],
  };
}

function makeUnits(coords: [number, number, number?][]) {
  return coords.map(([x, y, life = 0], i) => [`npc_dota_hero_hero${i}`, x, y, i < 5 ? 2 : 3, 1, 1, life] as [string, number, number, number, number, number, number]);
}

// Scenario 1: two skirmishes far apart + a global spell damage tick from across the map.
const players1 = Array.from({ length: 10 }, (_, i) =>
  makePlayer(
    i,
    i === 5 ? [[100, "Hero0"]] : i === 2 ? [[101, "Hero6"]] : [],
  ),
);
const D1: Report = {
  id: 1,
  start: 1000,
  duration: 1800,
  player: 0,
  team: 2,
  won: true,
  score: [10, 10],
  lead: [0],
  swings: [],
  players: players1,
  parsed: true,
  fights: [[95, 105]],
};
const coords1: [number, number, number?][] = [
  [0, 0, 0],          // 0: player
  [300, 100, 0],      // 1: ally near player
  [8000, 8000, 0],    // 2: ally far away (dies)
  [-4000, 4000, 0],   // 3: unrelated ally
  [-4000, 4200, 0],   // 4: unrelated ally
  [200, 50, 0],       // 5: enemy near player (dies)
  [8100, 8050, 0],    // 6: enemy killer far away
  [8200, 8100, 0],    // 7: enemy bystander far away
  [-7000, -7000, 0],  // 8: global spell caster far away
  [5000, -5000, 0],   // 9: unrelated enemy
];
const W1: Window = {
  start: 90,
  end: 110,
  frames: [
    { t: 99, hp: 1000, mana: 500, flags: [], buttons: {}, units: makeUnits(coords1), seen_by_enemy: 1 },
    {
      t: 102,
      hp: 800,
      mana: 400,
      flags: [],
      buttons: {},
      units: makeUnits(coords1.map((c, i) => (i === 5 || i === 2 ? [c[0], c[1], 2] : c))),
      seen_by_enemy: 1,
    },
  ],
  events: [],
  orders: [],
  hits: [[99.5, "hero8", "hero0", 350]],
  casts: [],
};

const f1 = framing(D1, W1, 95, 105);
assert.equal(f1.show.has(0), true, "player participates");
assert.equal(f1.show.has(1), true, "ally near player's fight participates");
assert.equal(f1.show.has(5), true, "victim in player's fight participates");
assert.equal(f1.show.has(8), true, "global damage dealer participates");
assert.equal(f1.show.has(2), false, "victim of far skirmish excluded");
assert.equal(f1.show.has(6), false, "killer in far skirmish excluded");
assert.equal(f1.show.has(7), false, "bystander in far skirmish excluded");
assert.equal(f1.inFight.has(deathKey({ t: 100, slot: 5 })), true);
assert.equal(f1.inFight.has(deathKey({ t: 101, slot: 2 })), false);
assert.ok(f1.view[0] > -3000 && f1.view[2] < 3000, `fallback box must not stretch to far skirmish or global caster: ${f1.view}`);
assert.ok(f1.view[1] > -3000 && f1.view[3] < 3000, `fallback box Y must stay near player's fight: ${f1.view}`);

// dynamicView in fight mode stays on player + participant, ignoring global caster.
const v1 = dynamicView(D1, W1, 99, f1.show, "fight");
const cx1 = (v1[0] + v1[2]) / 2;
const cy1 = (v1[1] + v1[3]) / 2;
assert.ok(Math.hypot(cx1, cy1) < 1000, `camera must stay near (0,0), got (${cx1}, ${cy1})`);

// dynamicView prefers living player's cluster (>= 2 participants) over a larger cluster elsewhere.
const coords2: [number, number, number?][] = [
  [0, 0, 0],       // 0: living player
  [400, 0, 0],     // 1: 1 participant with player
  [5000, 5000, 0], // 2: other cluster
  [5200, 5000, 0], // 3: other cluster
  [5400, 5000, 0], // 4: other cluster
  [5600, 5000, 0], // 5: other cluster
  [0, 0, 2],
  [0, 0, 2],
  [0, 0, 2],
  [0, 0, 2],
];
const W2: Window = { ...W1, frames: [{ t: 99, hp: 1000, mana: 500, flags: [], buttons: {}, units: makeUnits(coords2), seen_by_enemy: 1 }] };
const v2 = dynamicView(D1, W2, 99, new Set([0, 1, 2, 3, 4, 5]), "fight");
assert.ok(Math.hypot((v2[0] + v2[2]) / 2, (v2[1] + v2[3]) / 2) < 1000, "prefer living player's cluster with >= 2 heroes");

// When player is alone (only 1 hero in player's cluster), pick the densest cluster instead.
const v3 = dynamicView(D1, W2, 99, new Set([0, 2, 3, 4, 5]), "fight");
assert.ok(Math.hypot((v3[0] + v3[2]) / 2 - 5300, (v3[1] + v3[3]) / 2 - 5000) < 1000, "fall back to densest cluster when player is alone");

// Scenario 2: player far from all death groups -> pick the biggest chained group.
const players3 = Array.from({ length: 10 }, (_, i) =>
  makePlayer(
    i,
    i === 5 ? [[100, "Hero1"]] : i === 6 ? [[101, "Hero2"]] : i === 7 ? [[102, "Hero2"]] : [],
  ),
);
const D3: Report = { ...D1, players: players3 };
const coords3: [number, number, number?][] = [
  [-6000, -6000, 0], // 0: player far away
  [0, 0, 0],         // 1
  [7000, 7000, 0],   // 2
  [7100, 7100, 0],   // 3
  [7200, 7200, 0],   // 4
  [100, 0, 0],       // 5: group A (1 death)
  [7000, 7000, 0],   // 6: group B (chained with 7, 2500 units apart)
  [9500, 7000, 0],   // 7: group B
  [-8000, 8000, 0],  // 8
  [-8000, 8000, 0],  // 9
];
const W3: Window = { ...W1, hits: [], frames: [{ t: 100, hp: 1000, mana: 500, flags: [], buttons: {}, units: makeUnits(coords3), seen_by_enemy: 1 }] };
const f3 = framing(D3, W3, 95, 105);
assert.equal(f3.inFight.has(deathKey({ t: 101, slot: 6 })), true, "biggest chained group selected");
assert.equal(f3.inFight.has(deathKey({ t: 102, slot: 7 })), true, "chained death within 3000 included");
assert.equal(f3.inFight.has(deathKey({ t: 100, slot: 5 })), false, "smaller distant group excluded");

// Scenario 3: moments() drops casts of non-participants and keeps all deaths, marking outside ones.
const casts: Cast[] = [
  [99, 5, "item_blink", -1, null], // participant
  [99.5, 6, "item_blink", -1, null], // non-participant from far skirmish
];
const list = moments(D1, [], [], casts, 95, 105, f1.show, f1.inFight);
const castOwners = list.filter((m) => m.kind === "cast").map((m) => m.who);
assert.deepEqual(castOwners, [5], "non-participant cast must be dropped");
const deathRows = list.filter((m) => m.kind === "death");
assert.equal(deathRows.length, 2, "all deaths kept so the score adds up");
assert.equal(deathRows.find((d) => d.target === 5)?.outside, undefined, "in-fight death not marked outside");
assert.equal(deathRows.find((d) => d.target === 2)?.outside, true, "far death marked outside");

// Scenario 4: moving chase - player kills A at (0,0) and 16s later kills B 3470 units away,
// plus a global ultimate kill of C far away (7500 units) that stays inFight without stretching the camera box.
const players4 = Array.from({ length: 10 }, (_, i) =>
  makePlayer(
    i,
    i === 5
      ? [[100, "Hero0"]]
      : i === 6
        ? [[116, "Hero0"]]
        : i === 7
          ? [[118, "Hero0"]]
          : i === 2
            ? [[110, "Hero8"]]
            : [],
  ),
);
const D4: Report = { ...D1, players: players4 };
const base4 = (p0: [number, number]): [number, number, number?][] => [
  [p0[0], p0[1], 0],
  [p0[0] + 200, p0[1], 0],
  [-8000, 8000, 0], // 2: unrelated far death
  [-6000, -6000, 0],
  [-6000, -5800, 0],
  [100, 0, 0],      // 5: killed at t=100 near (0,0)
  [3500, 0, 0],     // 6: killed at t=116 near (3470,0)
  [7500, -7500, 0], // 7: killed by player's global ult far away
  [-7900, 8000, 0], // 8: killer in unrelated far skirmish
  [8000, 8000, 0],
];
const W4: Window = {
  ...W1,
  start: 95,
  end: 125,
  hits: [],
  frames: [
    { t: 99.5, hp: 1000, mana: 500, flags: [], buttons: {}, units: makeUnits(base4([0, 0])), seen_by_enemy: 1 },
    { t: 109.5, hp: 1000, mana: 500, flags: [], buttons: {}, units: makeUnits(base4([1800, 0])), seen_by_enemy: 1 },
    { t: 115.5, hp: 1000, mana: 500, flags: [], buttons: {}, units: makeUnits(base4([3470, 0])), seen_by_enemy: 1 },
    { t: 117.5, hp: 1000, mana: 500, flags: [], buttons: {}, units: makeUnits(base4([3470, 0])), seen_by_enemy: 1 },
  ],
};
const f4 = framing(D4, W4, 95, 120);
assert.equal(f4.inFight.has(deathKey({ t: 100, slot: 5 })), true, "first kill A belongs to player's fight");
assert.equal(f4.inFight.has(deathKey({ t: 116, slot: 6 })), true, "second kill B 3470 units away belongs to player's fight");
assert.equal(f4.inFight.has(deathKey({ t: 118, slot: 7 })), true, "global kill C by player belongs to player's fight");
assert.equal(f4.inFight.has(deathKey({ t: 110, slot: 2 })), false, "unrelated far skirmish stays outside");
assert.equal(f4.show.has(5) && f4.show.has(6) && f4.show.has(7), true, "all player's victims are participants");
assert.equal(f4.show.has(2) || f4.show.has(8), false, "unrelated far skirmish heroes excluded");
assert.ok(f4.view[1] > -3000 && f4.view[3] < 3000, `global kill at y=-7500 must not pull camera box: ${f4.view}`);
assert.ok(f4.view[0] <= 100 && f4.view[2] >= 3500, `camera box spans both A (100) and B (3500): ${f4.view}`);
const m4 = moments(D4, [], [], [], 95, 120, f4.show, f4.inFight).filter((m) => m.kind === "death");
assert.equal(m4.find((d) => d.target === 5)?.outside, undefined);
assert.equal(m4.find((d) => d.target === 6)?.outside, undefined);
assert.equal(m4.find((d) => d.target === 7)?.outside, undefined);
assert.equal(m4.find((d) => d.target === 2)?.outside, true);

// Internal Valve item keys resolve to readable Dota item names without waiting for /live/names.
assert.equal(label(D1, "item_invis_sword"), "Shadow Blade");
assert.equal(label(D1, "InvisSword"), "Shadow Blade");
assert.equal(label(D1, "item_sheepstick"), "Scythe of Vyse");

// dynamicView leaves ample padding around edge heroes so portraits and hit tags are not clipped.
assert.ok(v1[2] - 300 >= 1000, `camera right edge should leave margin past hero at x=300: ${v1}`);
assert.ok(0 - v1[0] >= 1000, `camera left edge should leave margin past hero at x=0: ${v1}`);

console.log("OK: camera");

// Being dragged: Skewer moves the player 900 units, an ally's short nudge is not reported.
{
  const at = (t: number, x: number) => ({ t, units: makeUnits(Array.from({ length: 10 }, (_, i) => [i ? 0 : x, 0])) });
  const W = {
    frames: [at(10, 0), at(11, 0), at(11.6, 500), at(12.2, 900), at(14, 950)],
    events: [
      [11, "MODIFIER_ADD", "hero5", "hero0", "modifier_magnataur_skewer_impact", 1],
      [12.2, "MODIFIER_REMOVE", "hero5", "hero0", "modifier_magnataur_skewer_impact", 1],
      [13, "MODIFIER_ADD", "hero5", "hero0", "modifier_knockback", 1],
      [13, "MODIFIER_ADD", "hero0", "hero0", "modifier_item_forcestaff_active", 1],
    ],
  } as unknown as Window;
  const moves = carries(D1, W);
  assert.equal(moves.length, 1);
  assert.deepEqual([moves[0].by, moves[0].dist, moves[0].from], [5, 900, [0, 0]]);
  assert.equal(moveText(moves[0]), "Тебя увезли Skewer на 900");
}
console.log("carried: ok");
