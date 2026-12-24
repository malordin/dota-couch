/** Who hit whom during the last moment, from the combat log of the replay, and how it is drawn. */
import type { Report, Window } from "./api";
import type { Marker } from "./effects";

/** `from` is a hero slot, or the kind of a unit that is not a hero. */
export type Hit = { from: number | string; to: number; value: number };

/** Game seconds one arrow adds up and stays on screen. */
const SPAN = 1;

export const slots = (D: Report) => new Map(D.players.map((p, i) => [p.unit.replace("npc_dota_hero_", ""), i]));

const source = (name: string) =>
  name.includes("tower")
    ? "башня"
    : name.includes("fountain")
      ? "фонтан"
      : name.includes("roshan")
        ? "Рошан"
        : name.includes("neutral")
          ? "нейтралы"
          : name.includes("creep") || name.includes("siege")
            ? "крипы"
            : "призывы";

/** Every blow a hero took. Old matches only kept the ones on the player. */
export const blows = (W: Window): NonNullable<Window["hits"]> =>
  W.hits ?? W.events.filter((e) => e[1] === "DAMAGE").map((e) => [e[0], e[2], e[3], e[5]]);

export function hits(D: Report, W: Window, T: number): Hit[] {
  const slot = slots(D);
  const sum = new Map<string, Hit>();
  for (const [t, attacker, victim, value] of blows(W)) {
    if (t <= T - SPAN || t > T) continue;
    const to = slot.get(victim);
    const from = slot.get(attacker) ?? source(attacker);
    if (to === undefined || from === to) continue;
    const key = from + ">" + to;
    const hit = sum.get(key);
    if (hit) hit.value += value;
    else sum.set(key, { from, to, value });
  }
  // Scratches would only add noise.
  return [...sum.values()].filter((h) => h.value >= 20);
}

function tag(g: CanvasRenderingContext2D, text: string, u: number, v: number, color: string) {
  g.font = "800 11px sans-serif";
  g.textAlign = "center";
  g.textBaseline = "middle";
  const width = g.measureText(text).width + 8;
  g.fillStyle = "#070b0eee";
  g.beginPath();
  g.roundRect(u - width / 2, v - 8, width, 16, 5);
  g.fill();
  g.fillStyle = color;
  g.fillText(text, u, v + 0.5);
}

/** `at` gives the screen place of a hero who has no portrait on the map. */
export function drawHits(
  g: CanvasRenderingContext2D,
  D: Report,
  found: Hit[],
  T: number,
  markers: Marker[],
  at: (slot: number) => [number, number],
) {
  const marker = new Map(markers.map((m) => [m.i, m]));
  const beside = new Map<number, number>();
  const total = new Map<number, number>();
  g.save();
  for (const { from, to, value } of found) {
    const b = marker.get(to);
    if (!b) continue;
    if (typeof from === "string") {
      const n = beside.get(to) ?? 0;
      beside.set(to, n + 1);
      tag(g, `${from} −${value}`, b.u + b.R + 36, b.v + 2 + n * 17, "#ffd7a8");
      continue;
    }
    total.set(to, (total.get(to) ?? 0) + value);
    const a = marker.get(from);
    const [au, av] = a ? [a.u, a.v] : at(from);
    const length = Math.hypot(b.u - au, b.v - av);
    const dx = length ? (b.u - au) / length : 0;
    const dy = length ? (b.v - av) / length : 1;
    // Two heroes hitting each other get two arrows side by side.
    const ox = -dy * 6;
    const oy = dx * 6;
    // From inside the attacker's portrait to the rim of the one hit: heroes in a fight stand close.
    const start = (a?.R ?? 0) * 0.55;
    const end = length - b.R + 3;
    if (end - start < 10) continue;
    const tip: [number, number] = [au + dx * end + ox, av + dy * end + oy];
    const neck: [number, number] = [tip[0] - dx * 11, tip[1] - dy * 11];
    const width = Math.min(6, 2.5 + value / 150);
    g.lineCap = "round";
    // A dark edge keeps the arrow readable on top of portraits.
    for (const [color, extra] of [["#05080a", 3], [D.players[from].ally ? "#46d69a" : "#ff7373", 0]] as const) {
      g.strokeStyle = g.fillStyle = color;
      g.lineWidth = width + extra;
      // The dashes run towards the one being hit.
      g.setLineDash(extra ? [] : [9, 4]);
      g.lineDashOffset = -T * 45;
      g.beginPath();
      g.moveTo(au + dx * start + ox, av + dy * start + oy);
      g.lineTo(...neck);
      g.stroke();
      g.setLineDash([]);
      g.beginPath();
      g.moveTo(...tip);
      g.lineTo(neck[0] - dy * (width + 3), neck[1] + dx * (width + 3));
      g.lineTo(neck[0] + dy * (width + 3), neck[1] - dx * (width + 3));
      g.closePath();
      g.lineWidth = extra;
      if (extra) g.stroke();
      g.fill();
    }
  }
  // One number for each hero being hit, last so that no arrow runs over it.
  for (const [to, value] of total) {
    const b = marker.get(to)!;
    tag(g, `−${value}`, b.u + b.R, b.v - b.R * 0.8, D.players[to].ally ? "#ff7373" : "#46d69a");
  }
  g.restore();
}

/** The deaths of the last few seconds, in words, in the corner of the map. */
export function drawFeed(g: CanvasRenderingContext2D, lines: { text: string; lost: boolean }[], h: number) {
  g.save();
  g.font = "800 14px sans-serif";
  g.textAlign = "left";
  g.textBaseline = "middle";
  lines.slice(-4).reverse().forEach(({ text, lost }, n) => {
    const v = h - 24 - n * 30;
    g.fillStyle = "#070b0eee";
    g.beginPath();
    g.roundRect(12, v - 13, g.measureText(text).width + 24, 26, 8);
    g.fill();
    g.fillStyle = lost ? "#ff7373" : "#46d69a";
    g.fillText(text, 24, v + 0.5);
  });
  g.restore();
}
