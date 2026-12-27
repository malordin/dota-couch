"use client";
import { useMemo } from "react";
import { tm } from "@/lib/format";
import { parseReview, type Moment } from "@/lib/review";
import { Timed } from "./ui";

type Props = {
  /** The stored review of this match. */
  text: string;
  /** The moment the replay was asked to show. */
  at: number;
  until?: number;
  score?: readonly [number, number];
  open: (t: number, until?: number) => void;
};

function pickNote(text: string, at: number, until?: number) {
  const { paragraphs, fights, moments, mistakes, exercise } = parseReview(text);
  const mistakeMoments: Moment[] = mistakes.map((m) => ({
    from: Math.max(0, m.t - 10),
    to: m.t + 3,
    range: m.time,
    text: m.text,
  }));
  const shared = (m: Moment) => Math.min(until ?? at, m.to) - Math.max(at, m.from);
  const findIn = (list: Moment[]) =>
    list.find((m) => at >= m.from && at <= m.to) ??
    (until ? list.filter((m) => shared(m) > 0).sort((a, b) => shared(b) - shared(a))[0] : undefined);
  // Mistakes and key fights take priority over broad game stages when the replay is right on one.
  const moment = findIn(mistakeMoments) ?? findIn(fights) ?? findIn(moments);
  // Only concrete short moments become jump chips; multi-minute stages already have inline timestamps.
  const shortMoments = moments.filter((m) => m.to - m.from <= 90);
  const all = [...fights, ...shortMoments, ...mistakeMoments].sort((a, b) => a.from - b.from);
  const said = moment?.text ?? [...paragraphs, exercise].find((p) => p.includes(tm(at)));
  return { all, moment, said };
}

/** Whether ReviewNote has anything to show for this moment (so the replay doesn't stack two cards). */
export function hasReviewNote(text: string | undefined, at: number, until?: number) {
  if (!text) return false;
  const { all, said } = pickNote(text, at, until);
  return Boolean(said || all.length);
}

/** Whether ReviewNote already has actual review text about this moment. */
export function hasReviewText(text: string | undefined, at: number, until?: number) {
  if (!text) return false;
  return Boolean(pickNote(text, at, until).said);
}

/** What the review said about the moment on screen, so it can be read while watching. */
export default function ReviewNote({ text, at, until, score, open }: Props) {
  const { all, moment, said } = useMemo(() => pickNote(text, at, until), [text, at, until]);
  if (!said && !all.length) return null;

  return (
    <section id="note" className="card p-4" aria-label="Из разбора">
      <div className="flex flex-wrap items-center gap-1.5">
        <h3 className="mr-auto font-semibold">Из разбора</h3>
        {all.map((m, i) => (
          <button
            key={m.range + "-" + i}
            type="button"
            aria-label={"Смотреть " + m.range}
            aria-current={m === moment || undefined}
            onClick={() => open(m.from, m.to)}
            className={
              "rounded-md px-2 py-0.5 font-mono text-[12px] " +
              (m === moment ? "bg-accent-soft font-bold text-accent ring-1 ring-accent/50" : "bg-raised text-dim hover:text-ink")
            }
          >
            {tm(m.from)}
          </button>
        ))}
      </div>
      <p className="mt-2 text-[14px] leading-relaxed">
        {said ? <Timed text={said} open={open} score={score} /> : <span className="text-dim">Про этот отрезок в разборе ничего нет.</span>}
      </p>
    </section>
  );
}
