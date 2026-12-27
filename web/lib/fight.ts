/** What one episode of the replay is about: who took part, where to look and what happened in order. */
import type { Cast, Report, Window } from "./api";
import { castIcon } from "./effects";
import { plural } from "./format";
import { blows, slots } from "./hits";
import { label, moveText, sample, type Band, type Move, type Step } from "./replay";

/** How close to a death a hero has to be to count as taking part, in world units. */
const NEAR = 1500;
/** Deaths within this distance chain into one skirmish. */
const GROUP_R = 3000;
/** How close the player must be to a skirmish to treat it as theirs. */
const PLAYER_NEAR = 2500;

const at = (W: Window, t: number) => W.frames[sample(W.frames, t)];
const distance = (a: { 0: number; 1: number }, b: { 0: number; 1: number }) => Math.hypot(a[0] - b[0], a[1] - b[1]);

export const deathsIn = (D: Report, from: number, to: number) =>
  D.players
    .flatMap((p, slot) => p.dead.map(([t, killer]) => ({ t, slot, killer })))
    .filter((d) => d.t >= from && d.t <= to)
    .sort((a, b) => a.t - b.t);

export const deathKey = (d: { t: number; slot: number }) => `${d.t}:${d.slot}`;

/** A death in words: who killed whom, from the player's side. */
export function killText(D: Report, d: { slot: number; killer: string }) {
  if (d.slot === D.player) return d.killer + " убил тебя";
  return (d.killer === D.players[D.player].hero ? "Ты" : d.killer) + " убил " + D.players[d.slot].hero;
}

export type CameraMode = "fight" | "me" | "all";
export type Framing = { show: Set<number>; view: [number, number, number, number]; inFight: Set<string> };

/** World bounds matching the 4096x4096 patch 7.42 map.webp. */
export const MAP_BOUNDS = { x0: -10014, x1: 9984, y0: -10748, y1: 10102 };

/** The heroes who took part and a fallback camera box for the episode. */
export function framing(D: Report, W: Window, from: number, to: number): Framing {
  const deaths = deathsIn(D, from, to);
  const place = (t: number, slot: number): [number, number] => {
    const q = at(W, t).units[slot];
    return [q[1], q[2]];
  };

  // Group deaths in the window by location (connected components within GROUP_R).
  const located = deaths.map((d) => ({ ...d, pos: place(d.t - 0.5, d.slot) }));
  const visited = new Set<number>();
  const groups: (typeof located)[] = [];
  for (let i = 0; i < located.length; i++) {
    if (visited.has(i)) continue;
    const group: typeof located = [];
    const queue = [i];
    visited.add(i);
    while (queue.length) {
      const idx = queue.shift()!;
      group.push(located[idx]);
      for (let j = 0; j < located.length; j++) {
        if (!visited.has(j) && distance(located[idx].pos, located[j].pos) <= GROUP_R) {
          visited.add(j);
          queue.push(j);
        }
      }
    }
    groups.push(group);
  }

  const myHero = D.players[D.player].hero;
  const mine = (d: (typeof located)[number]) => d.slot === D.player || d.killer === myHero;
  const playerDist = (d: (typeof located)[number]) => (d.slot === D.player ? 0 : distance(place(d.t - 0.5, D.player), d.pos));

  let fightDeaths: typeof located = [];
  let anchorDeaths: typeof located = [];
  if (groups.length) {
    const scored = groups.map((g) => ({ g, dist: Math.min(...g.map(playerDist)) }));
    const nearGroups = scored.filter((x) => x.dist <= PLAYER_NEAR).flatMap((x) => x.g);
    const mineDeaths = located.filter(mine);
    if (nearGroups.length || mineDeaths.length) {
      const seen = new Set<string>();
      for (const d of [...nearGroups, ...mineDeaths]) {
        const k = deathKey(d);
        if (!seen.has(k)) {
          seen.add(k);
          fightDeaths.push(d);
        }
      }
      // Distant global kills stay in the fight list without pulling the camera box across the map.
      const nearSet = new Set(nearGroups.map(deathKey));
      anchorDeaths = fightDeaths.filter((d) => nearSet.has(deathKey(d)) || playerDist(d) <= PLAYER_NEAR);
    } else {
      scored.sort((a, b) => b.g.length - a.g.length || a.dist - b.dist);
      fightDeaths = scored[0].g;
      anchorDeaths = fightDeaths;
    }
  }
  const inFight = new Set(fightDeaths.map(deathKey));

  const anchors = anchorDeaths.length
    ? anchorDeaths.map((d) => ({ t: d.t, pos: d.pos }))
    : W.frames.filter((f, i) => f.t >= from && f.t <= to && i % 30 === 0).map((f) => ({ t: f.t, pos: place(f.t, D.player) }));

  const show = new Set<number>([D.player, ...fightDeaths.map((d) => d.slot)]);
  for (const d of fightDeaths) {
    const killer = D.players.findIndex((p) => p.hero === d.killer);
    if (killer >= 0) show.add(killer);
  }

  const points: [number, number][] = anchors.map((a) => a.pos);
  for (const f of W.frames) {
    if (f.t < from - 2 || f.t > to) continue;
    f.units.forEach((q, i) => {
      if (q[6]) return;
      const here: [number, number] = [q[1], q[2]];
      if (anchors.some((a) => Math.abs(a.t - f.t) < 5 && distance(a.pos, here) < NEAR)) {
        show.add(i);
        points.push(here);
      } else if (i === D.player && anchors.some((a) => distance(a.pos, here) < NEAR * 2)) points.push(here);
    });
  }
  // Whoever traded damage with the player or a victim of this fight takes part too, without stretching the camera box.
  const core = new Set<number>([D.player, ...fightDeaths.map((d) => d.slot)]);
  const slot = slots(D);
  for (const [t, attacker, victim] of blows(W)) {
    const i = slot.get(attacker);
    const j = slot.get(victim);
    if (t >= from - 2 && t <= to && i !== undefined && j !== undefined && (core.has(i) || core.has(j))) show.add(i).add(j);
  }
  if (!points.length) points.push(place(from, D.player));
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const side = (values: number[]) => {
    const low = Math.min(...values) - 450;
    const high = Math.max(...values) + 450;
    const middle = (low + high) / 2;
    const half = Math.max(1600, (high - low) / 2);
    return [middle - half, middle + half];
  };
  const [x0, x1] = side(xs);
  const [y0, y1] = side(ys);
  return { show, view: [x0, y0, x1, y1], inFight };
}

/** Smoothly follows the live action so long fights moving across the map stay in frame. */
export function dynamicView(
  D: Report,
  W: Window,
  T: number,
  show: Set<number>,
  mode: CameraMode,
  aspect = 1.4,
): [number, number, number, number] {
  if (mode === "all") return [MAP_BOUNDS.x0, MAP_BOUNDS.y0, MAP_BOUNDS.x1, MAP_BOUNDS.y1];

  const fit = (cx: number, cy: number, halfW: number, halfH: number): [number, number, number, number] => {
    let hw = Math.max(halfW, 1750);
    let hh = Math.max(halfH, 1300);
    if (hw / hh < aspect) hw = hh * aspect;
    else hh = hw / aspect;
    const maxW = (MAP_BOUNDS.x1 - MAP_BOUNDS.x0) / 2;
    const maxH = (MAP_BOUNDS.y1 - MAP_BOUNDS.y0) / 2;
    hw = Math.min(hw, maxW);
    hh = Math.min(hh, maxH);
    const x0 = Math.max(MAP_BOUNDS.x0, Math.min(MAP_BOUNDS.x1 - hw * 2, cx - hw));
    const y0 = Math.max(MAP_BOUNDS.y0, Math.min(MAP_BOUNDS.y1 - hh * 2, cy - hh));
    return [x0, y0, x0 + hw * 2, y0 + hh * 2];
  };

  const cur = at(W, T);
  const me = cur.units[D.player];
  if (mode === "me" && me) return fit(me[1], me[2], 1900, 1450);

  // Pick the cluster of living participating heroes: prefer the living player's cluster when >= 2 heroes are in it.
  const alive = [...show]
    .map((i) => ({ i, q: cur.units[i] }))
    .filter((x) => x.q && !x.q[6]);
  if (!alive.length) return me ? fit(me[1], me[2], 1950, 1450) : [MAP_BOUNDS.x0, MAP_BOUNDS.y0, MAP_BOUNDS.x1, MAP_BOUNDS.y1];

  const CLUSTER_R = 2300;
  const clusters = alive.map((seed) => alive.filter((o) => Math.hypot(o.q[1] - seed.q[1], o.q[2] - seed.q[2]) <= CLUSTER_R));
  const withPlayer = clusters.filter((g) => g.length >= 2 && g.some((o) => o.i === D.player));
  let bestCluster = alive;
  if (withPlayer.length) {
    withPlayer.sort((a, b) => b.length - a.length);
    bestCluster = withPlayer[0];
  } else {
    let bestScore = -1;
    for (const group of clusters) {
      const score = group.length * 10 + (group.some((o) => o.i === D.player) ? 3 : 0);
      if (score > bestScore) {
        bestScore = score;
        bestCluster = group;
      }
    }
  }
  const clusterIds = new Set(bestCluster.map((x) => x.i));

  // Smooth the cluster box over a +-2.0s window to avoid jitter while tracking team movement.
  const samples = W.frames.filter((f) => f.t >= T - 2.0 && f.t <= T + 2.0);
  const useFrames = samples.length ? samples : [cur];
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  let count = 0;
  const cx0 = bestCluster.reduce((a, x) => a + x.q[1], 0) / bestCluster.length;
  const cy0 = bestCluster.reduce((a, x) => a + x.q[2], 0) / bestCluster.length;

  for (const f of useFrames) {
    for (const i of clusterIds) {
      const q = f.units[i];
      if (!q || q[6]) continue;
      if (Math.hypot(q[1] - cx0, q[2] - cy0) > CLUSTER_R + 600) continue;
      minX = Math.min(minX, q[1]);
      maxX = Math.max(maxX, q[1]);
      minY = Math.min(minY, q[2]);
      maxY = Math.max(maxY, q[2]);
      count++;
    }
  }
  if (!count) return fit(cx0, cy0, 1950, 1450);
  const cx = (minX + maxX) * 0.5;
  const cy = (minY + maxY) * 0.5;
  return fit(cx, cy, (maxX - minX) / 2 + 1150, (maxY - minY) / 2 + 950);
}

export type Moment = {
  t: number;
  kind: "cast" | "death" | "control" | "fail" | "move";
  who: number;
  text: string;
  key?: string;
  icon?: string;
  target?: number;
  outside?: boolean;
};

/** The episode as a short list: who pressed what, who died, what stopped the player. */
export function moments(
  D: Report,
  steps: Step[],
  bands: Band[],
  casts: Cast[],
  from: number,
  to: number,
  show?: Set<number>,
  inFight?: Set<string>,
  moves: Move[] = [],
): Moment[] {
  const list: Moment[] = casts
    .filter((c) => c[0] >= from - 3 && c[0] <= to && (!show || show.has(c[1])))
    .map(([t, who, key, target]) => ({
      t,
      kind: "cast",
      who,
      key,
      text: label(D, key),
      icon: castIcon(key),
      target: target >= 0 && target !== who ? target : undefined,
    }));
  for (const d of deathsIn(D, from, to)) {
    // The row reads "killer: killed whom → victim".
    const by = D.players.findIndex((p) => p.hero === d.killer);
    const outside = Boolean(inFight && inFight.size > 0 && !inFight.has(deathKey(d)));
    list.push({
      t: d.t,
      kind: "death",
      who: by < 0 ? d.slot : by,
      target: by < 0 ? undefined : d.slot,
      text: killText(D, d),
      ...(outside ? { outside: true } : {}),
    });
  }
  for (const b of bands)
    if (b.name !== "Мёртв")
      list.push({ t: b.from, kind: "control", who: D.player, text: `${b.name} на тебе, ${(b.to - b.from).toFixed(1)} с` });
  for (const m of moves)
    if (m.t >= from && m.t <= to)
      list.push({ t: m.t, kind: "move", who: m.by < 0 ? D.player : m.by, text: moveText(m) });
  for (const s of steps)
    if (s.count)
      list.push({ t: s.t, kind: "fail", who: D.player, text: s.what + (s.count > 1 ? ` (${s.count} ${plural(s.count, "раз", "раза", "раз")} подряд)` : "") });
  return list.sort((a, b) => a.t - b.t);
}
