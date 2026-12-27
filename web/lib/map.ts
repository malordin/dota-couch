/** Canvas renderer of the replay map. Uses the 4096x4096 patch 7.42 map with exact bounds. */
import type { Cast, Frame, Report, Unit, Window } from "./api";
import { MAP_FORTS, MAP_ROSHAN, MAP_TOWERS } from "./buildings";
import { drawGround, drawOverlay, drawTop, type Marker } from "./effects";
import { MAP_BOUNDS, deathsIn, killText } from "./fight";
import { drawFeed, drawHits, hits } from "./hits";
import type { Move } from "./replay";

/** Pinned to one commit, so the picture always matches MAP_BOUNDS. */
export const MAP_IMAGE =
  "https://raw.githubusercontent.com/sikleq/Oldgrowth/e87687ff29e3a7541969b828a63ca3353fac0d11/versions/7.42-v3/map.webp";

/** Units between two replay samples. Long jumps (blink, teleport, death) are not smoothed. */
export function between(a: Frame, b: Frame | undefined, t: number): Unit[] {
  if (!b || b.t <= a.t) return a.units;
  const k = Math.min(1, Math.max(0, (t - a.t) / (b.t - a.t)));
  return a.units.map((q, i) => {
    const n = b.units[i];
    if (!n || n[0] !== q[0] || n[6] !== q[6] || Math.hypot(n[1] - q[1], n[2] - q[2]) > 500) return q;
    const moved = q.slice() as Unit;
    moved[1] = q[1] + (n[1] - q[1]) * k;
    moved[2] = q[2] + (n[2] - q[2]) * k;
    return moved;
  });
}

type Options = {
  D: Report;
  units: Unit[];
  images: HTMLImageElement[];
  background: HTMLImageElement;
  W: Window;
  T: number;
  casts: Cast[];
  /** Slots of the heroes who take part; nobody else is drawn in zoomed modes. */
  show: Set<number>;
  moves?: Move[];
  view: [number, number, number, number];
  showMinimap?: boolean;
  showAllHeroes?: boolean;
  redraw: () => void;
};

function drawMinimap(
  g: CanvasRenderingContext2D,
  w: number,
  o: Options,
) {
  const size = w < 520 ? 86 : 132;
  const pad = 12;
  const mx = w - size - pad;
  const my = pad;
  const mw = MAP_BOUNDS.x1 - MAP_BOUNDS.x0;
  const mh = MAP_BOUNDS.y1 - MAP_BOUNDS.y0;
  const sx = (v: number) => mx + ((v - MAP_BOUNDS.x0) / mw) * size;
  const sy = (v: number) => my + ((MAP_BOUNDS.y1 - v) / mh) * size;

  g.save();
  g.beginPath();
  g.roundRect(mx, my, size, size, 12);
  g.clip();

  g.fillStyle = "#0b1014";
  g.fillRect(mx, my, size, size);
  if (o.background.naturalWidth) {
    g.globalAlpha = 0.72;
    g.drawImage(o.background, mx, my, size, size);
    g.globalAlpha = 1;
  }

  // Roshan pits.
  g.fillStyle = "#d9a653aa";
  for (const [rx, ry] of MAP_ROSHAN) {
    g.beginPath();
    g.arc(sx(rx), sy(ry), 2.5, 0, Math.PI * 2);
    g.fill();
  }

  // Towers & forts for spatial orientation.
  for (const [tx, ty] of MAP_TOWERS) {
    g.fillStyle = "#e6eef566";
    g.fillRect(sx(tx) - 1.5, sy(ty) - 1.5, 3, 3);
  }
  for (const [fx, fy] of MAP_FORTS) {
    g.fillStyle = fx < 0 ? "#46d69a99" : "#ff737399";
    g.fillRect(sx(fx) - 2.5, sy(fy) - 2.5, 5, 5);
  }

  // All 10 heroes on minimap: participants bright, others muted so context stays clear.
  o.units.forEach((q, i) => {
    if (!q || q[6]) return;
    const isMine = q[3] === o.D.team;
    const inFight = o.show.has(i);
    const isMe = i === o.D.player;
    g.globalAlpha = isMe || inFight ? 1 : 0.4;
    g.fillStyle = isMe ? "#ffffff" : isMine ? "#46d69a" : "#ff7373";
    g.beginPath();
    g.arc(sx(q[1]), sy(q[2]), isMe ? 3.8 : inFight ? 3 : 2.1, 0, Math.PI * 2);
    g.fill();
    if (isMe) {
      g.strokeStyle = "#46d69a";
      g.lineWidth = 1.4;
      g.stroke();
    }
  });
  g.globalAlpha = 1;

  // Camera viewport box.
  const [x0, y0, x1, y1] = o.view;
  const rx = sx(x0);
  const ry = sy(y1);
  const rw = Math.max(6, sx(x1) - rx);
  const rh = Math.max(6, sy(y0) - ry);
  g.strokeStyle = "#ffffff";
  g.lineWidth = 1.5;
  g.fillStyle = "#ffffff18";
  g.fillRect(rx, ry, rw, rh);
  g.strokeRect(rx, ry, rw, rh);

  g.restore();

  g.save();
  g.strokeStyle = "#ffffff44";
  g.lineWidth = 1;
  g.beginPath();
  g.roundRect(mx, my, size, size, 12);
  g.stroke();
  g.restore();
}

function drawTrails(g: CanvasRenderingContext2D, o: Options, x: (v: number) => number, y: (v: number) => number) {
  const from = o.T - 3.5;
  const frames = o.W.frames.filter((f) => f.t >= from && f.t <= o.T);
  if (frames.length < 2) return;
  const visible = o.showAllHeroes ? o.units.map((_, i) => i) : [...o.show];
  for (const i of visible) {
    const cur = o.units[i];
    if (!cur || cur[6]) continue;
    const isMine = cur[3] === o.D.team;
    const color = i === o.D.player ? "#ffffff" : isMine ? "#46d69a" : "#ff7373";
    g.save();
    g.strokeStyle = color;
    g.lineCap = "round";
    g.lineJoin = "round";
    for (let k = 1; k < frames.length; k++) {
      const a = frames[k - 1].units[i];
      const b = frames[k].units[i];
      if (!a || !b || a[6] || b[6] || Math.hypot(b[1] - a[1], b[2] - a[2]) > 700) continue;
      const p = k / frames.length;
      g.globalAlpha = p * (i === o.D.player ? 0.55 : 0.34);
      g.lineWidth = i === o.D.player ? 3.2 : 2.2;
      g.beginPath();
      g.moveTo(x(a[1]), y(a[2]));
      g.lineTo(x(b[1]), y(b[2]));
      g.stroke();
    }
    g.restore();
  }
}

/** Where the player was dragged from: a dashed arrow along the way, kept for a moment after. */
function drawCarried(g: CanvasRenderingContext2D, o: Options, x: (v: number) => number, y: (v: number) => number) {
  for (const m of o.moves ?? []) {
    if (o.T < m.t || o.T > m.end + 2.5) continue;
    const path = o.W.frames.filter((f) => f.t > m.t && f.t <= Math.min(o.T, m.end + 0.1)).map((f) => f.units[o.D.player]);
    if (!path.length) continue;
    const last = path[path.length - 1];
    const [sx, sy] = [x(m.from[0]), y(m.from[1])];
    const [ex, ey] = [x(last[1]), y(last[2])];
    g.save();
    g.strokeStyle = g.fillStyle = "#ffb347";
    g.shadowColor = "#000";
    g.shadowBlur = 6;
    g.lineWidth = 4;
    g.lineCap = "round";
    g.setLineDash([9, 8]);
    g.beginPath();
    g.moveTo(sx, sy);
    for (const q of path) g.lineTo(x(q[1]), y(q[2]));
    g.stroke();
    g.setLineDash([]);
    // Where you stood.
    g.lineWidth = 2.5;
    g.beginPath();
    g.arc(sx, sy, 9, 0, Math.PI * 2);
    g.stroke();
    if (Math.hypot(ex - sx, ey - sy) > 40) {
      const angle = Math.atan2(ey - sy, ex - sx);
      // Stops short of the portrait, which would cover the head of the arrow.
      const [hx, hy] = [ex - Math.cos(angle) * 30, ey - Math.sin(angle) * 30];
      g.beginPath();
      g.moveTo(hx + Math.cos(angle) * 9, hy + Math.sin(angle) * 9);
      g.lineTo(hx + Math.cos(angle + 2.5) * 13, hy + Math.sin(angle + 2.5) * 13);
      g.lineTo(hx + Math.cos(angle - 2.5) * 13, hy + Math.sin(angle - 2.5) * 13);
      g.fill();
    }
    g.font = "800 12px sans-serif";
    g.textAlign = "center";
    g.fillText(m.verb + (m.skill ? " · " + m.skill : ""), sx, sy + 26);
    g.restore();
  }
}

export function drawMap(canvas: HTMLCanvasElement, o: Options) {
  const rect = canvas.getBoundingClientRect();
  const ratio = Math.min(window.devicePixelRatio, 2);
  const w = rect.width;
  const h = rect.height;
  if (!w || !h) return;
  if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
    canvas.width = Math.round(w * ratio);
    canvas.height = Math.round(h * ratio);
  }
  const g = canvas.getContext("2d")!;
  g.setTransform(ratio, 0, 0, ratio, 0, 0);

  const { D, units, images, background } = o;
  const [x0, y0, x1, y1] = o.view;
  const scale = Math.min(w / (x1 - x0), h / (y1 - y0));
  const x = (v: number) => w / 2 + (v - (x0 + x1) / 2) * scale;
  const y = (v: number) => h / 2 - (v - (y0 + y1) / 2) * scale;

  g.fillStyle = "#0b1014";
  g.fillRect(0, 0, w, h);
  if (background.naturalWidth) {
    g.save();
    g.globalAlpha = 0.78;
    g.imageSmoothingEnabled = true;
    g.imageSmoothingQuality = "high";
    // Stretch X and Y independently to match exact non-square bounds of patch 7.42 map.webp.
    const left = x(MAP_BOUNDS.x0);
    const top = y(MAP_BOUNDS.y1);
    const mw = (MAP_BOUNDS.x1 - MAP_BOUNDS.x0) * scale;
    const mh = (MAP_BOUNDS.y1 - MAP_BOUNDS.y0) * scale;
    g.drawImage(background, left, top, mw, mh);
    g.restore();
    // Subtle dark vignette so portraits, spells and bars pop sharply against detailed terrain.
    g.fillStyle = "rgba(8, 12, 16, 0.22)";
    g.fillRect(0, 0, w, h);
  }

  // Subtle tower / roshan markers on the main map for spatial orientation.
  for (const [tx, ty] of MAP_TOWERS) {
    const px = x(tx);
    const py = y(ty);
    if (px < -10 || px > w + 10 || py < -10 || py > h + 10) continue;
    g.fillStyle = "rgba(235, 242, 248, 0.22)";
    g.strokeStyle = "rgba(0, 0, 0, 0.55)";
    g.lineWidth = 1;
    g.fillRect(px - 3, py - 3, 6, 6);
    g.strokeRect(px - 3, py - 3, 6, 6);
  }
  for (const [rx, ry] of MAP_ROSHAN) {
    const px = x(rx);
    const py = y(ry);
    if (px < -20 || px > w + 20 || py < -20 || py > h + 20) continue;
    g.strokeStyle = "rgba(235, 190, 95, 0.45)";
    g.lineWidth = 1.5;
    g.beginPath();
    g.arc(px, py, 7, 0, Math.PI * 2);
    g.stroke();
  }

  drawTrails(g, o, x, y);

  const scene = { g, W: o.W, D, T: o.T, casts: o.casts, x, y, px: (r: number) => r * scale, redraw: o.redraw };
  drawGround(scene);

  const baseRadius = o.showAllHeroes ? (w < 520 ? 11 : 15) : w < 520 ? 15 : 21;
  const slots = o.showAllHeroes ? units.map((_, i) => i) : [...o.show];
  const markers = slots
    .filter((i) => units[i])
    .map((i) => {
      const q = units[i];
      const u = x(q[1]);
      const v = y(q[2]);
      const mine = q[3] === D.team;
      return {
        i,
        u,
        v,
        ox: u,
        oy: v,
        color: mine ? "#46d69a" : "#ff7373",
        me: i === D.player,
        dead: Boolean(q[6]),
        unseen: !mine && q[D.team + 2] !== 1,
        muted: Boolean(o.showAllHeroes && !o.show.has(i) && i !== D.player),
      };
    });

  // Push overlapping alive portraits apart; a thin tether keeps each tied to its true spot.
  for (let n = 0; n < 22; n++) {
    for (const a of markers) {
      for (const b of markers) {
        if (a === b || a.me || a.dead) continue;
        const dx = a.u - b.u;
        const dy = a.v - b.v;
        const d = Math.hypot(dx, dy);
        // Wide enough apart for the arrow between two fighters to be seen.
        const room = baseRadius * 2 + 20;
        if (d >= room || b.dead) continue;
        const f = (room - d) * 0.55;
        a.u += d ? (dx * f) / d : f;
        a.v += d ? (dy * f) / d : a.i % 2 ? f : -f;
      }
    }
  }

  const padLeft = baseRadius + 24;
  const padRight = baseRadius + (w < 520 ? 36 : 56);
  const padTop = baseRadius + 32;
  const padBottom = baseRadius + 32;
  for (const a of markers) {
    if (w > padLeft + padRight) a.u = Math.min(w - padRight, Math.max(padLeft, a.u));
    if (h > padTop + padBottom) a.v = Math.min(h - padBottom, Math.max(padTop, a.v));
  }

  const drawn: Marker[] = [];
  for (const a of markers.sort((a, b) => Number(b.dead) - Number(a.dead) || Number(a.me) - Number(b.me))) {
    const R = a.dead ? baseRadius * 0.72 : a.me ? baseRadius + 3 : a.muted ? baseRadius * 0.8 : baseRadius;
    if (!a.dead) {
      if (Math.hypot(a.u - a.ox, a.v - a.oy) > 4) {
        g.save();
        g.strokeStyle = a.color;
        g.globalAlpha = 0.65;
        g.lineWidth = 1.25;
        g.beginPath();
        g.moveTo(a.ox, a.oy);
        g.lineTo(a.u, a.v);
        g.stroke();
        g.restore();
      }
      drawn.push({ i: a.i, u: a.u, v: a.v, color: a.color, me: a.me, R });
    }
    g.save();
    g.translate(a.u, a.v);
    g.globalAlpha = a.dead ? 0.5 : a.muted ? 0.45 : a.unseen ? 0.62 : 1;
    if (a.me && !a.dead) {
      g.beginPath();
      g.arc(0, 0, R + 5, 0, Math.PI * 2);
      g.strokeStyle = "#ffffff";
      g.lineWidth = 2.5;
      g.stroke();
      g.font = "800 10px sans-serif";
      g.textAlign = "center";
      g.fillStyle = "#090e12dd";
      g.beginPath();
      g.roundRect(-14, -R - 23, 28, 14, 4);
      g.fill();
      g.fillStyle = "#ffffff";
      g.fillText("ТЫ", 0, -R - 12.5);
    }
    g.beginPath();
    g.arc(0, 0, R, 0, Math.PI * 2);
    g.shadowColor = "#000";
    g.shadowBlur = 10;
    g.lineWidth = a.me ? 4 : 3.5;
    if (a.unseen && !a.dead) g.setLineDash([5, 4]);
    g.strokeStyle = a.dead ? "#6b7780" : a.color;
    g.stroke();
    g.setLineDash([]);
    g.shadowBlur = 0;

    g.save();
    g.clip();
    g.fillStyle = "#161d24";
    g.fill();
    if (a.dead) g.filter = "grayscale(1)";
    if (images[a.i]?.naturalWidth) g.drawImage(images[a.i], -1.78 * R, -R, 3.56 * R, 2 * R);
    g.restore();

    if (a.dead) {
      g.globalAlpha = 0.95;
      g.strokeStyle = a.color;
      g.lineWidth = 3;
      g.lineCap = "round";
      g.beginPath();
      g.moveTo(-R * 0.55, -R * 0.55);
      g.lineTo(R * 0.55, R * 0.55);
      g.moveTo(R * 0.55, -R * 0.55);
      g.lineTo(-R * 0.55, R * 0.55);
      g.stroke();
    }
    g.restore();
  }

  drawCarried(g, o, x, y); // over the portraits: the start is often under your own
  drawOverlay(scene, drawn);
  drawTop(scene);
  drawHits(g, D, hits(D, o.W, o.T), o.T, drawn, (i) => [x(units[i][1]), y(units[i][2])]);
  drawFeed(
    g,
    deathsIn(D, o.T - 4, o.T).map((d) => ({ text: killText(D, d), lost: D.players[d.slot].ally })),
    h,
  );
  if (o.showMinimap !== false) drawMinimap(g, w, o);
}
