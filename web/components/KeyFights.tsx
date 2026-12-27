"use client";
import { motion } from "motion/react";
import type { KeyFight, Report } from "@/lib/api";
import { killText } from "@/lib/fight";
import { fmt, portrait, tm } from "@/lib/format";
import { fmtK } from "@/lib/matchup";
import type { Moment } from "@/lib/review";
import FightReview, { useMatchChat } from "./FightReview";
import Rich from "./Rich";
import { Icon, Img } from "./ui";

type Props = {
  k: string;
  D: Report;
  fights: KeyFight[];
  notes: Moment[];
  open: (t: number, until?: number) => void;
};

const LANES: [string, string, string][] = [
  ["_top", "топ", "верхние"],
  ["_mid", "мид", "мидовые"],
  ["_bot", "низ", "нижние"],
];

function joinRu(parts: string[]) {
  if (parts.length <= 1) return parts[0] ?? "";
  return parts.slice(0, -1).join(", ") + " и " + parts.at(-1);
}

/** Compact Dota-slang summary of destroyed buildings ("T2, T3 мид и обе казармы", "нижние казармы"). */
function describeBuildings(keys: string[]) {
  const out: string[] = [];
  for (const [suffix, lane, adj] of LANES) {
    const laneKeys = keys.filter((k) => k.endsWith(suffix));
    if (!laneKeys.length) continue;
    const towers = (["tower1", "tower2", "tower3"] as const)
      .filter((t) => laneKeys.some((k) => k.includes(t)))
      .map((t) => "T" + t.slice(-1));
    const melee = laneKeys.some((k) => k.includes("melee_rax"));
    const range = laneKeys.some((k) => k.includes("range_rax"));
    if (towers.length && melee && range) out.push(`${towers.join(", ")} ${lane} и обе казармы`);
    else if (towers.length && (melee || range)) out.push(`${towers.join(", ")} ${lane} и ${melee ? "мили-казарму" : "рендж-казарму"}`);
    else if (towers.length) out.push(`${towers.join(", ")} ${lane}`);
    else if (melee && range) out.push(`${adj} казармы`);
    else if (melee) out.push(`мили-казарму ${lane}`);
    else if (range) out.push(`рендж-казарму ${lane}`);
  }
  const t4 = keys.filter((k) => k.includes("tower4")).length;
  if (t4 === 1) out.push("T4");
  else if (t4 >= 2) out.push("оба T4");
  if (keys.some((k) => k.includes("fort"))) out.push("трон");
  return joinRu(out);
}

function signed(v: number) {
  return (v >= 0 ? "+" : "−") + fmt(Math.abs(v));
}

function signedK(v: number) {
  return (v >= 0 ? "+" : "−") + fmtK(Math.abs(v));
}

function outcomeTitle(f: KeyFight) {
  if (f.kills > f.lost) return `Выиграли ${f.kills}:${f.lost}`;
  if (f.kills < f.lost) return `Проиграли ${f.kills}:${f.lost}`;
  return `Размен ${f.kills}:${f.lost}`;
}

export default function KeyFights({ k, D, fights, notes, open }: Props) {
  const needsChat = fights.some((f) => !notes.find((n) => Math.abs(n.from - f.start) <= 10));
  const chat = useMatchChat(k, needsChat);
  if (!fights.length) return null;

  return (
    <section id="key-fights" className="grid gap-3" aria-label="Файты, которые решили игру">
      <h2 className="text-lg font-bold tracking-tight">Файты, которые решили игру</h2>
      {fights.map((f) => {
        const tone = f.score > 0 ? "text-good" : f.score < 0 ? "text-bad" : "";
        const taken = describeBuildings(f.fell.filter(([, ours]) => !ours).map(([, , key]) => key));
        const lost = describeBuildings(f.fell.filter(([, ours]) => ours).map(([, , key]) => key));
        const impact: string[] = [];
        if (taken) impact.push("забрали " + taken);
        if (lost) impact.push("потеряли " + lost);
        if (f.roshan === true) impact.push("забрали Рошана");
        else if (f.roshan === false) impact.push("враги забрали Рошана");
        impact.push(signed(f.gold) + " золота в драке");
        if (f.lead.length === 2) impact.push(`лид ${signedK(f.lead[0])} → ${signedK(f.lead[1])}`);

        const note = notes.find((n) => Math.abs(n.from - f.start) <= 10);
        const maxDmg = Math.max(1, ...f.heroes.map((h) => h.damage));
        const groups = [
          { title: "Мы", bar: "var(--good)", ally: true },
          { title: "Враги", bar: "var(--bad)", ally: false },
        ].map((g) => {
          const teamSlots = D.players.map((_, slot) => slot).filter((slot) => D.players[slot].ally === g.ally);
          const absent = teamSlots.filter((slot) => {
            const h = f.heroes[slot];
            return Boolean(h && h.idle && h.damage === 0);
          });
          const active = teamSlots
            .filter((slot) => !absent.includes(slot))
            .sort((a, b) => (f.heroes[b]?.damage ?? 0) - (f.heroes[a]?.damage ?? 0));
          return { ...g, active, absent };
        });

        return (
          <motion.article
            key={f.start}
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            className="card grid min-w-0 gap-3 border-l-4 p-4 sm:p-5"
            style={{ borderLeftColor: f.score > 0 ? "var(--good)" : f.score < 0 ? "var(--bad)" : "var(--line)" }}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <button
                type="button"
                className="group flex items-center gap-2 font-mono text-[15px] font-bold text-accent"
                onClick={() => open(f.start, f.end)}
                aria-label={`Смотреть файт ${tm(f.start)}-${tm(f.end)}`}
              >
                <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-accent-soft transition-transform group-hover:scale-110">
                  <Icon name="play" size={13} fill />
                </span>
                {tm(f.start)}-{tm(f.end)}
              </button>
              <b className={"text-xl font-extrabold tracking-tight " + tone}>{outcomeTitle(f)}</b>
            </div>

            <p className="text-[14px] text-dim [overflow-wrap:anywhere]">{impact.join(" · ")}</p>

            {note ? (
              <p className="max-w-[74ch] text-[15px] leading-relaxed [overflow-wrap:anywhere]">
                <Rich text={note.text} open={open} />
              </p>
            ) : (
              <FightReview k={k} from={f.start} to={f.end} open={open} subtle chat={chat} />
            )}

            {f.deaths.length > 0 && (
              <div className="grid gap-1 border-t border-line pt-3 text-[13px]">
                {f.deaths.map(([t, slot, killer], i) => {
                  const p = D.players[slot];
                  if (!p) return null;
                  return (
                    <div key={`${t}-${slot}-${i}`} className="flex min-w-0 items-baseline gap-2">
                      <button type="button" className="time shrink-0 font-mono text-[12px]" onClick={() => open(t)}>
                        {tm(t)}
                      </button>
                      <span className={"min-w-0 [overflow-wrap:anywhere] " + (p.ally ? "text-bad" : "text-good")}>
                        {killText(D, { slot, killer })}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="border-t border-line pt-3">
              <h3 className="mb-2 text-[13px] font-semibold text-dim">Кто что сделал</h3>
              <div className="grid gap-4 md:grid-cols-2">
                {groups.map((g) => (
                  <div key={g.title} className="grid min-w-0 content-start gap-2">
                    <div className="text-[12px] font-bold uppercase text-dim">{g.title}</div>
                    {g.active.map((slot) => {
                      const p = D.players[slot];
                      const h = f.heroes[slot];
                      if (!p || !h) return null;
                      const width = Math.round((h.damage / maxDmg) * 100);
                      return (
                        <div key={slot} className="flex min-w-0 items-start gap-2.5">
                          <Img src={portrait(p.unit)} alt={p.hero} className="mt-0.5 h-7 w-11 shrink-0 rounded-md object-cover" />
                          <div className="grid min-w-0 flex-1 gap-1">
                            <div className="flex flex-wrap items-center gap-1.5 text-[13px] leading-tight">
                              <span className="font-semibold">{p.hero}</span>
                              {slot === D.player && (
                                <span className="rounded bg-accent-soft px-1.5 py-0.5 text-[11px] font-bold text-accent">Ты</span>
                              )}
                              {h.buyback && (
                                <span className="rounded bg-accent-soft px-1.5 py-0.5 text-[11px] font-semibold text-accent">выкуп</span>
                              )}
                              {h.damage === 0 ? (
                                <span className="rounded bg-raised px-1.5 py-0.5 text-[11px] text-dim">без урона</span>
                              ) : (
                                h.damage < 300 &&
                                h.healing < 500 && (
                                  <span className="rounded bg-raised px-1.5 py-0.5 text-[11px] text-dim">мало урона</span>
                                )
                              )}
                              <span className="ml-auto font-mono text-[12px] text-dim">{fmt(h.damage)}</span>
                            </div>
                            <div className="h-1.5 overflow-hidden rounded-full bg-raised">
                              <div className="h-full rounded-full" style={{ width: `${width}%`, background: g.bar }} />
                            </div>
                            {h.used.length > 0 && (
                              <div className="text-[12px] text-dim [overflow-wrap:anywhere]">{h.used.join(", ")}</div>
                            )}
                          </div>
                        </div>
                      );
                    })}
                    {g.absent.length > 0 && (
                      <div className="pt-1 text-[12px] text-dim [overflow-wrap:anywhere]">
                        Не участвовали:{" "}
                        {g.absent.map((slot) => D.players[slot].hero + (slot === D.player ? " (ты)" : "")).join(", ")}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </motion.article>
        );
      })}
    </section>
  );
}
