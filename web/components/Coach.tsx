"use client";
import { motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { ask, request, type ChatMessage } from "@/lib/api";
import { tm } from "@/lib/format";
import Rich from "./Rich";
import { Icon } from "./ui";

export const REVIEW = "Разбери эту катку: что я делал не так, и проверь свои советы по ходу игры, где ты был прав, а где нет.";
const IDEAS = ["Что мне тренировать после этой игры?", "Разбери мою самую дорогую смерть", "Где мы отдали преимущество?"];

type Props = {
  k: string;
  hero: string;
  /** Moment on screen when the replay tab is open. */
  time: () => number | undefined;
  open: (t: number) => void;
  close: () => void;
  /** Non-zero when the Advice tab asks to send REVIEW right away. */
  autoReview?: number;
  onAutoReview?: () => void;
};

/** Chat about the current match. The server runs the pi agent with the match data and replay tools. */
export default function Coach({ k, hero, time, open, close, autoReview = 0, onAutoReview }: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  /** What was said while the match was running. */
  const [played, setPlayed] = useState<ChatMessage[]>([]);
  const [ready, setReady] = useState<boolean | null>(null);
  const [provider, setProvider] = useState<"astra" | "gemini">("astra");
  const [loginCmd, setLoginCmd] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [tick, setTick] = useState(0);
  const end = useRef<HTMLDivElement>(null);
  const current = useRef(k);
  const handledReview = useRef(0);
  current.current = k;

  // Cleared only for another match: the reread below must not blank the conversation.
  useEffect(() => {
    setMessages([]);
    setPlayed([]);
    setReady(null);
    setError("");
  }, [k]);
  useEffect(() => {
    let stale = false;
    request<{
      ready: boolean;
      provider?: "astra" | "gemini";
      login_command?: string;
      busy: boolean;
      messages: ChatMessage[];
      played: ChatMessage[];
    }>("/personal/chat?key=" + k)
      .then((r) => {
        if (stale) return;
        setReady(r.ready);
        setProvider(r.provider === "gemini" ? "gemini" : "astra");
        setLoginCmd(r.login_command || "");
        setMessages(r.messages);
        setPlayed(r.played);
        // An answer is still being written (the panel was closed meanwhile): check again soon.
        setBusy(r.busy);
        setNote(r.busy ? "Тренер ещё отвечает" : "");
        if (r.busy) setTimeout(() => !stale && setTick((n) => n + 1), 3000);
      })
      .catch((e) => !stale && (setReady(false), setError(e.message)));
    return () => {
      stale = true;
    };
  }, [k, tick]);

  useEffect(() => {
    // Esc closes the panel, unless a dialog on top of it takes the key.
    const esc = (e: KeyboardEvent) => e.key === "Escape" && !document.querySelector("dialog[open]") && close();
    addEventListener("keydown", esc);
    return () => removeEventListener("keydown", esc);
  }, []);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, note, ready]);

  useEffect(() => {
    if (!autoReview) {
      handledReview.current = 0;
      return;
    }
    if (autoReview === handledReview.current || !ready || busy) return;
    handledReview.current = autoReview;
    onAutoReview?.();
    send(REVIEW);
  }, [autoReview, ready, busy]);

  const send = async (message: string) => {
    message = message.trim();
    if (!message || busy) return;
    const key = k;
    const t = time();
    setBusy(true);
    setError("");
    setText("");
    setNote("Тренер думает");
    setMessages((m) => [...m, { role: "user", text: message }]);
    try {
      await ask("/personal/chat?key=" + key, { message, t }, (answer, lookingUp) => {
        setNote(lookingUp ? "Смотрю повтор" : answer ? "" : "Тренер думает");
        if (current.current === key && answer)
          setMessages((m) => [...(m.at(-1)?.role === "coach" ? m.slice(0, -1) : m), { role: "coach", text: answer }]);
      });
    } catch (e) {
      if (current.current === key) setError((e as Error).message);
    }
    // Another match is open by now: its own state was read when it opened.
    if (current.current !== key) return;
    setBusy(false);
    setNote("");
  };

  const reset = async () => {
    await request("/personal/chat?key=" + k, true, { reset: true }).catch((e) => setError(e.message));
    setTick((n) => n + 1);
  };

  return (
    <motion.aside
      data-coach
      aria-label="Чат с тренером"
      initial={{ x: "105%" }}
      animate={{ x: 0 }}
      exit={{ x: "105%" }}
      transition={{ type: "spring", stiffness: 320, damping: 34 }}
      className="fixed top-0 right-0 bottom-0 z-40 flex w-full flex-col border-l border-line bg-side shadow-(--shadow) sm:w-[430px] xl:w-[380px] 2xl:w-[430px]"
    >
      <div className="flex items-center gap-3 border-b border-line p-4">
        <span className="grid h-10 w-10 place-items-center rounded-full bg-[linear-gradient(135deg,#4d74f0,#9a5cf0)] text-white">
          <Icon name="chat" />
        </span>
        <div className="min-w-0 flex-1">
          <b className="block">Тренер</b>
          <span className="block truncate text-[12px] text-dim">
            {hero} · {provider === "gemini" ? "Gemini 4 neon" : "Астра 6.3"}
          </span>
        </div>
        {messages.length > 0 && !busy && (
          <button className="time text-[13px]" onClick={() => confirm("Стереть переписку про эту катку?") && reset()}>
            Очистить
          </button>
        )}
        <button
          className="grid h-10 w-10 place-items-center rounded-xl text-dim hover:bg-raised hover:text-ink"
          aria-label="Закрыть чат"
          onClick={close}
        >
          <Icon name="close" />
        </button>
      </div>

      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-4" aria-live="polite">
        {ready === null && <div className="skeleton h-16" />}
        {ready === false && !error && (
          <div className="card p-4 text-[14px]">
            <b className="mb-1 block text-[15px]">Подключи тренера</b>
            {provider === "gemini" ? (
              <>
                <p className="mb-2 text-dim">
                  Один раз войди в Gemini на сервере. Выполни в каталоге с <code>compose.yaml</code>:
                </p>
                <code className="block rounded-lg bg-bg p-2.5 break-all select-all">
                  {loginCmd || "docker compose exec -e HOME=/agy coach agy login --no-browser"}
                </code>
              </>
            ) : (
              <>
                <p className="mb-2 text-dim">
                  Один раз войди в ChatGPT из pi на сервере. Выполни в каталоге с <code>compose.yaml</code>:
                </p>
                <code className="block rounded-lg bg-bg p-2.5 break-all select-all">docker compose exec coach pi</code>
                <p className="mt-2 text-dim">
                  Внутри набери <code>/login openai-codex</code>, потом <code>/quit</code>.
                </p>
              </>
            )}
            <button className="btn mt-3" onClick={() => setTick((n) => n + 1)}>
              Проверить снова
            </button>
          </div>
        )}
        {ready && played.length > 0 && !busy && !messages.some((m) => m.text === REVIEW) && (
          <button className="btn btn-primary shrink-0" onClick={() => send(REVIEW)}>
            Разобрать игру и советы из неё
          </button>
        )}
        {ready && !messages.length && !busy && (
          <div className="mt-auto grid gap-2">
            <p className="text-dim">Спроси про эту игру. Тренер видит статистику и сам открывает нужные секунды повтора.</p>
            {IDEAS.map((idea, i) => (
              <motion.button
                key={idea}
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 0.15 + i * 0.07 }}
                className="btn justify-start text-left font-normal"
                onClick={() => send(idea)}
              >
                {idea}
              </motion.button>
            ))}
          </div>
        )}
        {messages.map((m, i) => (
          <motion.div
            key={i}
            initial={{ opacity: 0, y: 10, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            className={
              "max-w-[92%] rounded-2xl px-4 py-2.5 text-[15px] whitespace-pre-wrap [overflow-wrap:anywhere] " +
              (m.role === "user"
                ? "self-end rounded-br-md bg-[linear-gradient(120deg,#4d74f0,#7c5cf0)] text-white"
                : "self-start rounded-bl-md border border-line bg-card")
            }
          >
            {m.role === "coach" ? <Rich text={m.text} open={open} /> : m.text}
          </motion.div>
        ))}
        {note && (
          <p className="typing flex items-center gap-2 text-[13px] text-dim">
            <span>
              <i />
              <i />
              <i />
            </span>
            {note}
          </p>
        )}
        {error && <p className="rounded-xl bg-bad/15 p-3 text-[14px] text-bad">{error}</p>}
        <div ref={end} />
      </div>

      <form
        className="flex items-end gap-2 border-t border-line p-3"
        onSubmit={(e) => {
          e.preventDefault();
          send(text);
        }}
      >
        <textarea
          id="question"
          className="field max-h-32 min-h-[44px] resize-none [field-sizing:content]"
          rows={1}
          maxLength={2000}
          value={text}
          placeholder={time() === undefined ? "Спроси тренера" : "Спроси про момент " + tm(time()!)}
          disabled={!ready}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              send(text);
            }
          }}
        />
        <button className="btn btn-primary h-[44px] px-3" aria-label="Отправить" disabled={!ready || busy || !text.trim()}>
          <Icon name="send" />
        </button>
      </form>
    </motion.aside>
  );
}
