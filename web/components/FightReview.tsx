"use client";
import { useEffect, useState } from "react";
import { ask, request, type ChatMessage } from "@/lib/api";
import { tm } from "@/lib/format";
import Rich from "./Rich";
import { Icon } from "./ui";

type Props = { k: string; from: number; to: number; open: (t: number) => void };

/** The coach's review of one fight. It lives in the match chat, so it is kept and can be asked about. */
export default function FightReview({ k, from, to, open }: Props) {
  const question = `Разбери драку ${tm(from)}-${tm(to)}`;
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let stale = false;
    let again: ReturnType<typeof setTimeout>;
    request<{ busy: boolean; messages: ChatMessage[] }>("/personal/chat?key=" + k)
      .then((r) => {
        if (stale) return;
        const at = r.messages.findLastIndex((m) => m.role === "user" && m.text === question);
        const saved = at < 0 ? "" : (r.messages[at + 1]?.text ?? "");
        setText(saved);
        // An answer is being written, maybe this one: look again soon.
        setNote(r.busy && !saved ? "Тренер ещё отвечает" : "");
        if (r.busy && !saved) again = setTimeout(() => setTick((n) => n + 1), 3000);
      })
      .catch(() => {});
    return () => {
      stale = true;
      clearTimeout(again);
    };
  }, [k, question, tick]);

  const run = async () => {
    setError("");
    setNote("Тренер смотрит драку, это около минуты");
    try {
      await ask("/personal/chat?key=" + k, { message: question, fight: [from, to] }, (answer) => {
        setText(answer);
        if (answer) setNote("");
      });
    } catch (e) {
      setError((e as Error).message);
    }
    setNote("");
  };

  return (
    <div id="review" className="mt-3 grid gap-2" aria-live="polite">
      {text ? (
        <p className="rounded-xl bg-raised/70 px-3 py-2 text-[14px] whitespace-pre-wrap">
          <Rich text={text} open={open} />
        </p>
      ) : (
        !note && (
          <button type="button" className="btn btn-primary justify-center gap-2" onClick={run}>
            <Icon name="chat" />
            Разобрать драку
          </button>
        )
      )}
      {note && <p className="text-[13px] text-dim">{note}…</p>}
      {error && <p className="rounded-xl bg-bad/15 px-3 py-2 text-[13px] text-bad">{error}</p>}
    </div>
  );
}
