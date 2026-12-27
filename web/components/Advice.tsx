"use client";
import { motion } from "motion/react";
import type { ChatMessage } from "@/lib/api";
import { tm } from "@/lib/format";
import { Answer, groupExchanges, parseBlocks, questionLabel } from "./Live";
import Rich from "./Rich";
import { item, stagger } from "./Review";

type Props = {
  messages: ChatMessage[];
  open: (t: number) => void;
  review: () => void;
};

/** All live advice from this match, in game order, with jump-to-replay times. */
export default function Advice({ messages, open, review }: Props) {
  const exchanges = groupExchanges(messages);
  return (
    <motion.section id="advice" variants={stagger} initial="hidden" animate="shown" className="grid max-w-[960px] gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[14px] text-dim">Советы тренера во время этой игры. Нажми на время, чтобы открыть повтор.</p>
        <button id="review-advice" type="button" className="btn" onClick={review}>
          Разобрать эти советы с тренером
        </button>
      </div>

      <div className="grid gap-4">
        {exchanges.map(({ question, answer }, i) => {
          const clock = question.clock;
          const timed = typeof clock === "number" && clock >= 0;
          const hadTimed = exchanges.slice(0, i).some((e) => typeof e.question.clock === "number" && e.question.clock >= 0);
          const untimedLabel = (typeof clock === "number" && clock < 0) || !hadTimed ? "Пики" : "Без времени";
          const died = question.text.startsWith("Я умер");
          return (
            <motion.article key={i} variants={item} className="card grid min-w-0 gap-3 p-4">
              <div className="flex flex-wrap items-baseline gap-2.5">
                {timed ? (
                  <button
                    type="button"
                    className="time font-mono text-[15px]"
                    // A few seconds before the question: at the very second of a death there is nothing left to see.
                    onClick={() => open(Math.max(0, clock - 5))}
                    aria-label={"Открыть повтор на " + tm(clock)}
                  >
                    {tm(clock)}
                  </button>
                ) : (
                  <span className="rounded-md bg-raised px-2 py-0.5 text-[12px] font-semibold text-dim">{untimedLabel}</span>
                )}
                <p className={"min-w-0 flex-1 text-[15px] [overflow-wrap:anywhere] " + (died ? "font-semibold text-bad" : "font-semibold")}>
                  {questionLabel(question)}
                </p>
              </div>
              {answer && <Answer text={answer.text} open={open} />}
            </motion.article>
          );
        })}
      </div>
    </motion.section>
  );
}

/** Small replay card showing what the coach advised within 60 s before the shown moment. */
export function AdviceNote({ messages, at, open }: { messages?: ChatMessage[]; at: number; open: (t: number) => void }) {
  if (!messages?.length) return null;
  const exchanges = groupExchanges(messages);
  let picked: { clock: number; answer: string } | null = null;
  for (const { question, answer } of exchanges) {
    const c = question.clock;
    if (typeof c === "number" && c >= 0 && c <= at + 1 && at - c <= 60 && answer?.text) {
      if (!picked || c >= picked.clock) picked = { clock: c, answer: answer.text };
    }
  }
  if (!picked) return null;

  const { blocks } = parseBlocks(picked.answer);
  const shown = blocks.filter((b) => b.head === "ПРИЧИНА" || b.head === "СЕЙЧАС" || b.head === "КУПИТЬ");

  return (
    <section id="advice-note" className="card p-4" aria-label="Тренер тогда сказал">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold">Тренер тогда сказал</h3>
        <span className="rounded-md bg-raised px-2 py-0.5 font-mono text-[12px] text-dim">{tm(picked.clock)}</span>
      </div>
      {shown.length ? (
        <div className="mt-2 grid gap-2 text-[14px] leading-relaxed">
          {shown.map((b) => (
            <p key={b.head} className="[overflow-wrap:anywhere]">
              <b className="mr-1.5 text-[12px] uppercase" style={{ color: b.color }}>
                {b.title}:
              </b>
              <Rich text={b.text} open={open} />
            </p>
          ))}
        </div>
      ) : (
        <p className="mt-2 text-[14px] leading-relaxed [overflow-wrap:anywhere]">
          <Rich text={picked.answer} open={open} />
        </p>
      )}
    </section>
  );
}
