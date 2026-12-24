/** Turns fights and deaths of the match summary into a list a person can choose from. */
import type { Report } from "./api";

export type Episode = {
  /** Where the replay opens and how far it runs. */
  open: number;
  until: number;
  from: number;
  to: number;
  kind: "fight" | "death";
  /** Slots of the heroes who died: the player's team and the enemy. */
  lost: number[];
  killed: number[];
  died: boolean;
  killer?: string;
  myKills: number;
  /** Lead change over the minutes of the episode. */
  gold: number;
  buildings: string[];
};

type Death = { t: number; slot: number; killer: string };

export function episodes(D: Report): Episode[] {
  const me = D.players[D.player];
  const deaths: Death[] = D.players.flatMap((p, slot) => p.dead.map(([t, killer]) => ({ t, slot, killer })));
  deaths.sort((a, b) => a.t - b.t);
  const used = new Set<Death>();

  const gold = (from: number, to: number) => {
    if (!D.lead.length) return 0;
    const at = (minute: number) => D.lead[Math.min(D.lead.length - 1, Math.max(0, minute))];
    return at(Math.ceil(to / 60)) - at(Math.floor(from / 60));
  };

  const build = (kind: Episode["kind"], from: number, to: number, inside: Death[]): Episode => {
    const mine = inside.find((d) => d.slot === D.player);
    // Open on the player's death, else on the first one: a fight is longer than the replay shows at once.
    const key = (mine ?? inside[0])?.t ?? from;
    const open = Math.max(0, Math.floor(kind === "death" ? key - 8 : Math.max(from, key - 12)));
    return {
      open,
      until: kind === "death" ? key + 1 : Math.min(D.duration, open + 28),
      from,
      to,
      kind,
      lost: inside.filter((d) => D.players[d.slot].ally).map((d) => d.slot),
      killed: inside.filter((d) => !D.players[d.slot].ally).map((d) => d.slot),
      died: Boolean(mine),
      killer: mine?.killer,
      myKills: inside.filter((d) => !D.players[d.slot].ally && d.killer === me.hero).length,
      gold: gold(from, to),
      buildings: inside.flatMap((d) => D.players[d.slot].losses.filter(([t]) => t === d.t).map(([, b]) => b)),
    };
  };

  const list = D.fights.map(([from, to]) => {
    // Fights can overlap: each death is counted once, in the first of them.
    const inside = deaths.filter((d) => !used.has(d) && d.t >= from - 1 && d.t <= to + 1);
    inside.forEach((d) => used.add(d));
    return build("fight", from, to, inside);
  });
  for (const d of deaths)
    if (d.slot === D.player && !used.has(d)) list.push(build("death", d.t - 8, d.t + 1, [d]));

  return list.filter((e) => e.lost.length || e.killed.length).sort((a, b) => a.from - b.from);
}

/** The fight or death a stretch of time belongs to. */
export function episodeAt(list: Episode[], from: number, to: number) {
  const shared = (e: Episode) => Math.min(to, Math.max(e.to, e.until)) - Math.max(from, e.open);
  return list.filter((e) => shared(e) >= 0).sort((a, b) => shared(b) - shared(a))[0];
}

export function outcome(e: Episode): { text: string; tone: "good" | "bad" | "dim" } {
  if (e.kind === "death") return { text: "Тебя убил " + e.killer, tone: "bad" };
  const score = e.killed.length + ":" + e.lost.length;
  if (e.killed.length > e.lost.length) return { text: "Выиграли " + score, tone: "good" };
  if (e.killed.length < e.lost.length) return { text: "Проиграли " + score, tone: "bad" };
  return { text: "Размен " + score, tone: "dim" };
}

export function buildingName(keys: string[]) {
  if (!keys.length) return "";
  if (keys.some((k) => k === "fort")) return "пал трон";
  if (keys.some((k) => k.includes("rax"))) return "потеряли казарму";
  return keys.some((k) => k.startsWith("tower")) ? "потеряли башню" : "потеряли строение";
}
