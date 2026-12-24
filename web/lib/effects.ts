/** What heroes cast, drawn on the map. Radii and durations are approximate and change with game patches. */
import type { Cast, Frame, HeroState, Report, Window } from "./api";
import { label, sample } from "./replay";

type Shape = "blackhole" | "wave" | "zone" | "saw" | "spin" | "shield" | "portal" | "blink" | "line";
/** [shape, radius in world units, seconds, color] */
type Effect = [Shape, number, number, string];

const EFFECTS: Record<string, Effect> = {
  enigma_black_hole: ["blackhole", 420, 4, "#b56bff"],
  enigma_midnight_pulse: ["zone", 550, 9, "#7b5cd6"],
  faceless_void_chronosphere: ["zone", 500, 5, "#8f7bff"],
  tidehunter_ravage: ["wave", 1250, 1.6, "#5fe0c0"],
  magnataur_reverse_polarity: ["wave", 430, 1.2, "#6fb6ff"],
  earthshaker_echo_slam: ["wave", 700, 1.2, "#e0a050"],
  treant_overgrowth: ["wave", 800, 1.5, "#7ddc6a"],
  axe_berserkers_call: ["zone", 315, 2.6, "#ff5d4d"],
  shredder_whirling_death: ["spin", 325, 0.9, "#c9f27a"],
  shredder_chakram: ["saw", 200, 6, "#c9f27a"],
  shredder_chakram_2: ["saw", 200, 6, "#c9f27a"],
  skywrath_mage_mystic_flare: ["zone", 170, 2.4, "#ffe27a"],
  disruptor_static_storm: ["zone", 450, 5, "#6fc8ff"],
  disruptor_kinetic_field: ["zone", 325, 4, "#6fc8ff"],
  invoker_emp: ["zone", 675, 2.9, "#c58bff"],
  sandking_epicenter: ["wave", 700, 3, "#e8b45a"],
  crystal_maiden_freezing_field: ["zone", 810, 8, "#9fe3ff"],
  death_prophet_silence: ["zone", 425, 1.5, "#c58bff"],
  drow_ranger_wave_of_silence: ["line", 250, 1, "#bfe9ff"],
  item_shivas_guard: ["wave", 900, 2.6, "#8fdcff"],
  item_pipe: ["wave", 1200, 1.2, "#ff9ad5"],
  item_crimson_guard: ["wave", 1200, 1.2, "#ff7a5c"],
  item_mekansm: ["wave", 1200, 1.2, "#6dffa0"],
  item_guardian_greaves: ["wave", 1200, 1.2, "#6dffa0"],
  item_black_king_bar: ["shield", 0, 7, "#ffd257"],
  item_lotus_orb: ["shield", 0, 6, "#5ff0e6"],
  item_blade_mail: ["shield", 0, 5.5, "#ff9d42"],
  item_glimmer_cape: ["shield", 0, 5, "#d9c6ff"],
  item_satanic: ["shield", 0, 6, "#ff5d6c"],
  item_tpscroll: ["portal", 130, 3, "#7fd4ff"],
  furion_teleportation: ["portal", 130, 3, "#8dffa8"],
  item_blink: ["blink", 0, 1.2, "#7fd4ff"],
  antimage_blink: ["blink", 0, 1.2, "#c58bff"],
  queenofpain_blink: ["blink", 0, 1.2, "#ff7aa8"],
};

export const KEY_ITEM_RE =
  /item_(black_king_bar|blink|overwhelming_blink|swift_blink|arcane_blink|sheepstick|bloodthorn|orchid|nullifier|silver_edge|invis_sword|manta|satanic|abyssal_blade|refresher|force_staff|hurricane_pike|lotus_orb|glimmer_cape|cyclone|wind_waker|shivas_guard|pipe|crimson_guard|guardian_greaves|mekansm|bkb|blade_mail|ethereal_blade|aeon_disk)/;

/** Filter out routine spam so the fight log reads like a highlight reel by default. */
export function isKeyCast(key: string): boolean {
  if (key in EFFECTS) return true;
  if (KEY_ITEM_RE.test(key)) return true;
  if (/black_hole|chronosphere|ravage|reverse_polarity|echo_slam|overgrowth|global_silence|supernova|epicenter|freezing_field|fiends_grip|flaming_lasso|doom|reapers_scythe|duel|arena|chaotic_offering|exorcism|metamorphosis|eldritch|amphibian_rhapsody|roar|primal_roar|static_storm|kinetic_field|refraction|meld|psi_blades/.test(key))
    return true;
  return false;
}

/** Stat toggles, consumables and wards: they would drown the casts that matter. */
const NOISE = /power_treads|phase_boots|sabatons|quelling|tango|clarity|flask|ironwood|return_chakram|ward_|^ability_|courier/;

/** Seconds an icon stays above the caster. */
const POPUP = 1.6;

export const castIcon = (key: string) =>
  "https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/" +
  (key.startsWith("item_") ? "items/" + key.slice(5) : "abilities/" + key) +
  ".png";

const icons = new Map<string, HTMLImageElement>();
function icon(key: string, ready: () => void) {
  let image = icons.get(key);
  if (!image) {
    image = new Image();
    image.onload = ready;
    image.src = castIcon(key);
    icons.set(key, image);
  }
  return image.naturalWidth ? image : null;
}

const sees = (frame: Frame, i: number, side: number) => {
  const q = frame.units[i];
  return Boolean(q && (!side || q[3] === side || q[side + 2] === 1));
};
const at = (W: Window, t: number) => W.frames[sample(W.frames, t)];

/** Casts worth showing that the chosen side could see. */
export function visibleCasts(W: Window, side: number): Cast[] {
  return (W.casts ?? []).filter(([t, hero, key, target]) => {
    if (NOISE.test(key)) return false;
    const frame = at(W, t);
    return sees(frame, hero, side) || (target >= 0 && sees(frame, target, side));
  });
}

export function stateOf(W: Window, hero: number, t: number): HeroState | undefined {
  return W.states?.findLast((s) => s[1] === hero && s[0] <= t + 0.0001);
}

export type Scene = {
  g: CanvasRenderingContext2D;
  W: Window;
  D: Report;
  T: number;
  casts: Cast[];
  x: (v: number) => number;
  y: (v: number) => number;
  /** World units to pixels. */
  px: (r: number) => number;
  redraw: () => void;
};

const circle = (g: CanvasRenderingContext2D, u: number, v: number, r: number) => {
  g.beginPath();
  g.arc(u, v, Math.max(0, r), 0, Math.PI * 2);
};

/** Ongoing ground effects, drawn under the portraits. */
export function drawGround({ g, W, T, casts, x, y, px }: Scene) {
  for (const [t, hero, key, target, aim] of casts) {
    const effect = EFFECTS[key];
    const age = T - t;
    if (age < -0.05) continue;
    // Spells thrown at a hero get a short tracer, so it is clear who was picked.
    if (target >= 0 && target !== hero && age < 0.7) {
      const a = at(W, t).units[hero];
      const b = at(W, T).units[target];
      if (a && b) {
        g.save();
        g.globalAlpha = 1 - age / 0.7;
        g.strokeStyle = effect?.[3] ?? "#ffe7a3";
        g.lineWidth = 3;
        g.setLineDash([10, 6]);
        g.lineDashOffset = -age * 90;
        g.beginPath();
        g.moveTo(x(a[1]), y(a[2]));
        g.lineTo(x(b[1]), y(b[2]));
        g.stroke();
        g.restore();
      }
    }
    if (!effect) continue;
    const [shape, radius, lasts, color] = effect;
    if (age > lasts || shape === "shield") continue;
    const from = at(W, t).units[hero];
    if (!from) continue;
    const [cx, cy] = aim ?? [from[1], from[2]];
    const u = x(cx);
    const v = y(cy);
    const r = px(radius);
    const fade = Math.min(1, (lasts - age) / Math.min(0.6, lasts / 2));
    g.save();
    g.globalAlpha = Math.max(0, fade);
    g.strokeStyle = color;
    g.fillStyle = color;
    g.lineWidth = 2;
    if (shape === "blackhole") {
      const hole = g.createRadialGradient(u, v, r * 0.08, u, v, r);
      hole.addColorStop(0, "#000000");
      hole.addColorStop(0.35, "#14002ee6");
      hole.addColorStop(0.75, "#7b35d980");
      hole.addColorStop(1, "#b56bff00");
      g.fillStyle = hole;
      circle(g, u, v, r);
      g.fill();
      g.strokeStyle = "#d9b3ff";
      for (let i = 0; i < 5; i++) {
        const turn = age * 3.2 + (i * Math.PI * 2) / 5;
        g.beginPath();
        for (let s = 0; s <= 1; s += 0.08) {
          const a = turn + s * 3.4;
          const d = r * (1 - s * 0.85);
          g[s ? "lineTo" : "moveTo"](u + Math.cos(a) * d, v + Math.sin(a) * d);
        }
        g.stroke();
      }
      g.setLineDash([6, 7]);
      circle(g, u, v, r);
      g.stroke();
    } else if (shape === "wave") {
      g.globalAlpha *= 0.55;
      g.setLineDash([5, 8]);
      circle(g, u, v, r);
      g.stroke();
      g.setLineDash([]);
      g.globalAlpha = Math.max(0, fade);
      const grown = r * Math.min(1, 0.15 + age / (lasts * 0.85));
      const ring = g.createRadialGradient(u, v, grown * 0.7, u, v, grown);
      ring.addColorStop(0, color + "00");
      ring.addColorStop(1, color + "70");
      g.fillStyle = ring;
      circle(g, u, v, grown);
      g.fill();
      g.lineWidth = 3;
      g.stroke();
    } else if (shape === "zone") {
      g.globalAlpha *= 0.2;
      circle(g, u, v, r);
      g.fill();
      g.globalAlpha = Math.max(0, fade);
      g.setLineDash([9, 6]);
      g.lineDashOffset = -age * 25;
      circle(g, u, v, r);
      g.stroke();
    } else if (shape === "saw" || shape === "spin") {
      // A chakram stays out until its caster calls it back.
      const back = W.casts?.find((c) => c[1] === hero && c[0] > t && c[2].includes("return_chakram"));
      if (shape === "saw" && back && T > back[0]) {
        g.restore();
        continue;
      }
      g.translate(u, v);
      g.rotate(age * 9);
      g.globalAlpha *= 0.18;
      circle(g, 0, 0, r);
      g.fill();
      g.globalAlpha = Math.max(0, fade);
      g.lineWidth = 3;
      for (let i = 0; i < 8; i++) {
        g.rotate(Math.PI / 4);
        g.beginPath();
        g.arc(0, 0, r * 0.86, 0, 0.45);
        g.lineTo(r * Math.cos(0.6), r * Math.sin(0.6));
        g.stroke();
      }
    } else if (shape === "portal") {
      g.translate(u, v);
      for (let i = 0; i < 3; i++) {
        g.rotate(age * (2 + i));
        g.beginPath();
        g.arc(0, 0, r * (1 - i * 0.24), 0, Math.PI * 1.4);
        g.stroke();
      }
    } else if (shape === "blink") {
      const a = at(W, t - 0.1).units[hero];
      const b = at(W, t + 0.25).units[hero];
      if (a && b) {
        g.setLineDash([3, 7]);
        g.lineWidth = 3;
        g.beginPath();
        g.moveTo(x(a[1]), y(a[2]));
        g.lineTo(x(b[1]), y(b[2]));
        g.stroke();
        g.setLineDash([]);
        circle(g, x(a[1]), y(a[2]), 6 + age * 22);
        g.stroke();
      }
    } else if (shape === "line" && aim) {
      const head = Math.min(1, age / 0.45);
      g.globalAlpha *= 0.45;
      g.lineCap = "round";
      g.lineWidth = r * 2;
      g.beginPath();
      g.moveTo(x(from[1]), y(from[2]));
      g.lineTo(x(from[1] + (cx - from[1]) * head), y(from[2] + (cy - from[2]) * head));
      g.stroke();
    }
    g.restore();
  }
}

export type Marker = { i: number; u: number; v: number; color: string; me: boolean; R: number };

/** Health, control, shields and cast icons, drawn over the portraits. */
export function drawOverlay({ g, W, T, casts, redraw }: Scene, markers: Marker[]) {
  for (const { i, u, v, color, R } of markers) {
    for (const [t, hero, key, target] of casts) {
      const effect = EFFECTS[key];
      const owner = target >= 0 ? target : hero;
      if (effect?.[0] !== "shield" || owner !== i || T < t - 0.05 || T - t > effect[2]) continue;
      g.save();
      g.strokeStyle = effect[3];
      g.lineWidth = 3;
      g.globalAlpha = 0.95;
      g.setLineDash([14, 6]);
      g.lineDashOffset = -(T - t) * 30;
      circle(g, u, v, R + 9);
      g.stroke();
      g.globalAlpha = 0.16;
      g.fillStyle = effect[3];
      g.fill();
      g.restore();
    }

    const now = stateOf(W, i, T);
    if (now) {
      const [, , flags, hp, max] = now;
      const width = R * 2.1;
      const left = u - width / 2;
      const top = v + R + 4;
      const before = stateOf(W, i, T - 1)?.[3] ?? hp;
      g.fillStyle = "#05080acc";
      g.fillRect(left - 1, top - 1, width + 2, 6);
      // The pale part is health lost during the last second.
      g.fillStyle = "#fff2c8";
      g.fillRect(left, top, (width * Math.max(before, hp)) / max, 4);
      g.fillStyle = color;
      g.fillRect(left, top, (width * hp) / max, 4);

      const status: [string, string][] = [];
      if (flags.some((f) => ["stun", "hex", "nightmare", "command_restricted", "taunt"].includes(f)))
        status.push(["СТАН", "#ffd257"]);
      else if (flags.includes("silence")) status.push(["САЙЛ", "#c58bff"]);
      else if (flags.includes("mute")) status.push(["МУТ", "#d4dce3"]);
      else if (flags.includes("root")) status.push(["РУТ", "#7ddc6a"]);
      if (status.length) {
        const [txt, fill] = status[0];
        g.font = "800 9px sans-serif";
        const pw = g.measureText(txt).width + 10;
        const ph = 14;
        const py = top + 7;
        g.fillStyle = "#090e12ee";
        g.beginPath();
        g.roundRect(u - pw / 2, py, pw, ph, 4);
        g.fill();
        g.strokeStyle = fill;
        g.lineWidth = 1.25;
        g.stroke();
        g.fillStyle = fill;
        g.textAlign = "center";
        g.textBaseline = "middle";
        g.fillText(txt, u, py + ph / 2 + 0.5);
      }
    }

    const fresh = casts.filter((c) => c[1] === i && T >= c[0] - 0.05 && T - c[0] < POPUP).slice(-3);
    fresh.forEach(([t, , key], n) => {
      const image = icon(key, redraw);
      if (!image) return;
      const age = Math.max(0, T - t);
      const h = R * 1.15;
      const w = (h * image.naturalWidth) / image.naturalHeight;
      const left = u - (fresh.length * (w + 3)) / 2 + n * (w + 3);
      const top = v - R - h - 8 - Math.min(1, age * 4) * 4;
      g.save();
      g.globalAlpha = Math.min(1, (POPUP - age) * 2.5);
      g.shadowColor = "#000";
      g.shadowBlur = 8;
      g.drawImage(image, left, top, w, h);
      g.shadowBlur = 0;
      g.strokeStyle = color;
      g.lineWidth = 1.5;
      g.strokeRect(left, top, w, h);
      g.restore();
    });
  }
}

/** Drawn last: a swirl over the heroes caught inside, and the names of the big effects. */
export function drawTop({ g, W, D, T, casts, x, y, px }: Scene) {
  const labels: [number, number][] = [];
  for (const [t, hero, key, , aim] of casts) {
    const effect = EFFECTS[key];
    const age = T - t;
    if (!effect || age < -0.05) continue;
    const [shape, radius, lasts, color] = effect;
    if (age > lasts || radius < 300) continue;
    const from = at(W, t).units[hero];
    if (!from) continue;
    const u = x(aim?.[0] ?? from[1]);
    const v = y(aim?.[1] ?? from[2]);
    const r = px(radius);
    g.save();
    g.globalAlpha = Math.max(0, Math.min(1, (lasts - age) * 2));
    if (shape === "blackhole") {
      g.globalCompositeOperation = "lighter";
      g.strokeStyle = "#8a3fe0aa";
      g.lineWidth = 4;
      g.lineCap = "round";
      for (let i = 0; i < 6; i++) {
        const turn = age * 3.6 + (i * Math.PI) / 3;
        g.beginPath();
        for (let s = 0; s <= 1; s += 0.08) {
          const a = turn + s * 2.6;
          const d = r * (1.25 - s);
          g[s ? "lineTo" : "moveTo"](u + Math.cos(a) * d, v + Math.sin(a) * d);
        }
        g.stroke();
      }
      g.globalCompositeOperation = "source-over";
    }
    const name = label(D, key);
    g.font = "700 12px sans-serif";
    g.textAlign = "center";
    g.textBaseline = "middle";
    const width = g.measureText(name).width + 14;
    let top = Math.max(12, v + r * (shape === "wave" ? 0.75 : 1) + 12);
    // Effects cast on the same spot would print their names over each other.
    while (labels.some(([a, b]) => Math.abs(a - u) < 90 && Math.abs(b - top) < 22)) top += 22;
    labels.push([u, top]);
    g.fillStyle = "#0b1216e6";
    g.beginPath();
    g.roundRect(u - width / 2, top - 10, width, 20, 6);
    g.fill();
    g.fillStyle = color;
    g.fillText(name, u, top + 0.5);
    g.restore();
  }
}
