"use client";
import { useMemo } from "react";
import { tm } from "@/lib/format";
import { parseReview } from "@/lib/review";
import { Timed } from "./ui";

type Props = {
  /** The stored review of this match. */
  text: string;
  /** The moment the replay was asked to show. */
  at: number;
  until?: number;
  open: (t: number, until?: number) => void;
};

/** Whether ReviewNote has anything to show for this moment (so the replay doesn't stack two cards). */
export function hasReviewNote(text: string | undefined, at: number, until?: number) {
  if (!text) return false;
  const { paragraphs, moments, exercise } = parseReview(text);
  const shared = (m: { from: number; to: number }) => Math.min(until ?? at, m.to) - Math.max(at, m.from);
  const moment =
    moments.find((m) => at >= m.from && at < m.to) ??
    (until ? moments.filter((m) => shared(m) > 0).sort((a, b) => shared(b) - shared(a))[0] : undefined);
  const said = moment?.text ?? [...paragraphs, exercise].find((p) => p.includes(tm(at)));
  return Boolean(said || moments.length);
}

/** What the review said about the moment on screen, so it can be read while watching. */
export default function ReviewNote({ text, at, until, open }: Props) {
  const { paragraphs, moments, exercise } = useMemo(() => parseReview(text), [text]);
  const shared = (m: { from: number; to: number }) => Math.min(until ?? at, m.to) - Math.max(at, m.from);
  const moment =
    moments.find((m) => at >= m.from && at < m.to) ??
    (until ? moments.filter((m) => shared(m) > 0).sort((a, b) => shared(b) - shared(a))[0] : undefined);
  // A time pressed in the story or the advice: show the sentence it came from.
  const said = moment?.text ?? [...paragraphs, exercise].find((p) => p.includes(tm(at)));
  if (!said && !moments.length) return null;

  return (
    <section id="note" className="card p-4" aria-label="Из разбора">
      <div className="flex flex-wrap items-center gap-1.5">
        <h3 className="mr-auto font-semibold">Из разбора</h3>
        {moments.map((m) => (
          <button
            key={m.range}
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
        {said ? <Timed text={said} open={open} /> : <span className="text-dim">Про этот отрезок в разборе ничего нет.</span>}
      </p>
    </section>
  );
}
