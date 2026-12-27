"use client";
import { useEffect, useState } from "react";
import { ask, request, type ChatMessage } from "@/lib/api";
import { tm } from "@/lib/format";
import Rich from "./Rich";
import { Icon } from "./ui";

export type ChatState = { busy: boolean; messages: ChatMessage[] };

/** Fetches the match chat once per tab, polling only while the coach is still answering. */
export function useMatchChat(k: string, enabled = true): ChatState | null {
  const [chat, setChat] = useState<ChatState | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    setChat(null);
    setTick(0);
  }, [k]);

  useEffect(() => {
    if (!enabled || !k) return;
    let stale = false;
    let again: ReturnType<typeof setTimeout>;
    request<ChatState>("/personal/chat?key=" + encodeURIComponent(k))
      .then((r) => {
        if (stale) return;
        setChat(r);
        if (r.busy) again = setTimeout(() => setTick((n) => n + 1), 3000);
      })
      .catch(() => {});
    return () => {
      stale = true;
      clearTimeout(again);
    };
  }, [k, enabled, tick]);

  return chat;
}

type Props = {
  k: string;
  from: number;
  to: number;
  open: (t: number) => void;
  label?: string;
  subtle?: boolean;
  chat?: ChatState | null;
};

/** The coach's review of one fight or moment. It lives in the match chat, so it is kept and can be asked about. */
export default function FightReview({ k, from, to, open, label = "драку", subtle = false, chat }: Props) {
  const question = `Разбери ${label} ${tm(from)}-${tm(to)}`;
  const shared = chat !== undefined;
  const ownChat = useMatchChat(k, !shared);
  const state = shared ? chat : ownChat;
  const [liveText, setLiveText] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    setLiveText("");
    setNote("");
    setError("");
  }, [k, question]);

  const at = state ? state.messages.findLastIndex((m) => m.role === "user" && m.text === question) : -1;
  const saved = at < 0 ? "" : (state?.messages[at + 1]?.text ?? "");
  const text = liveText || saved;
  const shownNote = note || (!text && state?.busy ? "Тренер ещё отвечает" : "");

  const run = async () => {
    setError("");
    setNote(`Тренер смотрит ${label}, это около минуты`);
    try {
      await ask("/personal/chat?key=" + encodeURIComponent(k), { message: question, fight: [from, to] }, (answer) => {
        setLiveText(answer);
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
        !shownNote && (
          <button
            type="button"
            className={
              subtle
                ? "btn min-h-[36px] w-fit justify-center gap-1.5 px-3 py-1.5 text-[13px]"
                : "btn btn-primary justify-center gap-2"
            }
            onClick={run}
          >
            <Icon name="chat" size={subtle ? 15 : 18} />
            Разобрать {label}
          </button>
        )
      )}
      {shownNote && <p className="text-[13px] text-dim">{shownNote}…</p>}
      {error && <p className="rounded-xl bg-bad/15 px-3 py-2 text-[13px] text-bad">{error}</p>}
    </div>
  );
}
