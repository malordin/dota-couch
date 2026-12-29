"use client";
import { AnimatePresence, motion } from "motion/react";
import { memo, useCallback, useEffect, useRef, useState } from "react";
import { ask, request, type ChatMessage, type LiveGame, type LiveHistoryItem, type LiveState } from "@/lib/api";
import { dateOf, fmt, plural, portrait, tm } from "@/lib/format";
import Rich from "./Rich";
import { Icon, Img } from "./ui";

const ITEM = "https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/items/";
const BLOCKS: [string, string, string][] = [
  ["ПРИЧИНА", "Почему умер", "var(--bad)"],
  ["СЕЙЧАС", "Сейчас", "var(--good)"],
  ["БРАТЬ", "Брать", "var(--good)"],
  ["НЕ БРАТЬ", "Не брать", "var(--bad)"],
  ["ПЛАН НА ИГРУ", "План на игру", "var(--accent)"],
  ["КУПИТЬ", "Купить", "var(--accent)"],
  ["СЛЕДУЮЩИЕ 5 МИНУТ", "Следующие 5 минут", "var(--good)"],
  ["ОПАСАЙСЯ", "Опасайся", "var(--bad)"],
  ["ВИЖУ", "Вижу на скринах", "var(--dim)"],
];

/** Screenshots are scaled down in the browser: enough to read item icons, quick to send. */
type Program = { ipc?: { postMessage(m: string): void }; coachShot?: (url?: string | null) => void };

// The game tells nothing about the draft: in the program the pick question takes the screen with it.
// A program too old to answer costs the wait and nothing else.
function shotFromProgram(): Promise<string[]> {
  const page = window as Program;
  if (!page.ipc) return Promise.resolve([]);
  return new Promise((resolve) => {
    const done = async (url?: string | null) => {
      clearTimeout(timer);
      delete page.coachShot;
      try {
        resolve(url ? [await shrink(await (await fetch(url)).blob())] : []);
      } catch {
        resolve([]);
      }
    };
    const timer = setTimeout(done, 1500);
    page.coachShot = done;
    page.ipc!.postMessage("pick");
  });
}

async function shrink(file: Blob) {
  const image = await createImageBitmap(file);
  const scale = Math.min(1, 1920 / image.width);
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(image.width * scale);
  canvas.height = Math.round(image.height * scale);
  canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
  image.close();
  return canvas.toDataURL("image/jpeg", 0.88);
}

const BLOCK_RE = /^\s*(ВИЖУ|ПРИЧИНА|СЕЙЧАС|НЕ БРАТЬ|БРАТЬ|ПЛАН НА ИГРУ|КУПИТЬ|СЛЕДУЮЩИЕ 5 МИНУТ|ОПАСАЙСЯ)\s*:\s*/m;

export function parseBlocks(text: string) {
  const parts = text.split(BLOCK_RE);
  if (parts.length < 3) return { lead: "", blocks: [] as { head: string; title: string; color: string; text: string }[] };
  const blocks = BLOCKS.flatMap(([head, title, color]) => {
    const at = parts.indexOf(head);
    return at >= 0 ? [{ head, title, color, text: parts[at + 1].trim() }] : [];
  });
  return { lead: parts[0].trim(), blocks };
}

/** The coach's headed blocks as coloured cards; anything else stays plain text. */
export const Answer = memo(function Answer({ text, big, open }: { text: string; big?: boolean; open?: (t: number) => void }) {
  const { lead, blocks } = parseBlocks(text);
  // "What I see" is folded away next to an answer. Alone it is the answer: the model put everything there.
  const only = !lead && blocks.length === 1 && blocks[0].head === "ВИЖУ";
  if (!blocks.length || only)
    return (
      <p className={"card p-4 whitespace-pre-wrap [overflow-wrap:anywhere] " + (big ? "text-[17px]" : "text-[14px]")}>
        <Rich text={only ? blocks[0].text : text} open={open} />
      </p>
    );
  return (
    <div className="grid gap-2">
      {lead && (
        <p className="px-1 whitespace-pre-wrap [overflow-wrap:anywhere]">
          <Rich text={lead} open={open} />
        </p>
      )}
      {blocks.map(({ head, title, color, text: body }) =>
        head === "ВИЖУ" ? (
          <details key={head} className="card px-4 py-2 text-[13px] text-dim">
            <summary className="font-semibold">{title}</summary>
            <p className="mt-2 whitespace-pre-wrap [overflow-wrap:anywhere]">
              <Rich text={body} open={open} />
            </p>
          </details>
        ) : (
        <motion.section
          key={head}
          initial={{ opacity: 0, x: -12 }}
          animate={{ opacity: 1, x: 0 }}
          className="card border-l-4 px-4 py-3"
          style={{ borderLeftColor: color }}
        >
          <h3 className="text-[13px] font-bold uppercase" style={{ color }}>
            {title}
          </h3>
          <p className={"whitespace-pre-wrap [overflow-wrap:anywhere] " + (big ? "text-[18px] leading-relaxed" : "text-[14px]")}>
            <Rich text={body} open={open} />
          </p>
        </motion.section>
        ),
      )}
    </div>
  );
});

const Items = ({ list }: { list: string[] }) => (
  <div className="flex flex-wrap gap-1.5">
    {list.map((name, i) => (
      <Img key={name + i} src={ITEM + name.replace("item_", "") + ".png"} alt={name} className="h-9 w-12 rounded-md object-cover" />
    ))}
  </div>
);

function Known({ game }: { game: LiveGame }) {
  const stats: [string, string][] = [
    ["KDA", [game.kills, game.deaths, game.assists].join(" / ")],
    ["Золото", fmt(game.gold)],
    ["GPM", String(game.gpm)],
    ["Крипов", String(game.last_hits)],
  ];
  return (
    <>
      <div className="flex items-center gap-3">
        <Img src={portrait(game.hero)} className="h-14 w-24 rounded-xl object-cover" />
        <div>
          <b className="block text-[22px] leading-tight">{(game.clock < 0 ? "−" : "") + tm(Math.abs(game.clock))}</b>
          <span className="text-[13px] text-dim">
            уровень {game.level} · счёт <span className="text-good">{game.score[0]}</span>:
            <span className="text-bad">{game.score[1]}</span>
            {!game.alive && <b className="text-bad"> · мёртв {game.respawn} с</b>}
          </span>
        </div>
      </div>
      <dl className="grid grid-cols-4 gap-2">
        {stats.map(([name, value]) => (
          <div key={name} className="rounded-xl bg-raised px-2 py-1.5">
            <dt className="text-[11px] text-dim">{name}</dt>
            <dd className="text-[15px] font-bold">{value}</dd>
          </div>
        ))}
      </dl>
      <Items list={[...game.items, ...game.neutral]} />
      {game.stash.length > 0 && (
        <div>
          <p className="mb-1 text-[12px] text-dim">В стеше</p>
          <Items list={game.stash} />
        </div>
      )}
    </>
  );
}

/** What the coach is busy with, and for how long: a silent spinner looks like nothing was sent. */
function Waiting({ label }: { label: string }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const since = Date.now();
    const timer = setInterval(() => setSeconds(Math.round((Date.now() - since) / 1000)), 1000);
    return () => clearInterval(timer);
  }, []);
  return (
    <p className="card flex items-center gap-3 p-4" role="status">
      <span className="spinner" />
      {label}
      <span className="ml-auto font-mono text-[12px] text-dim">{seconds} с</span>
    </p>
  );
}

const MARKS = { ok: ["✓", "text-good"], no: ["✕", "text-bad"], same: ["↺", "text-dim"], reading: ["", "text-dim"] };

/** How fresh the look at each enemy's items is: an old or missing one is worth a click before buying. */
function EnemyGear({ list }: { list: NonNullable<LiveState["gear"]> }) {
  return (
    <p id="gear" className="flex flex-wrap gap-1.5 text-[12px]" aria-label="Свежесть закупа врагов">
      <span className="text-dim">Закуп врагов:</span>
      {list.map((e) => (
        <span key={e.hero} className={"rounded-full bg-raised px-2 " + (e.ago === null ? "text-bad" : e.ago > 420 ? "text-dim" : "text-good")}>
          {e.hero} {e.ago === null ? "не смотрел" : e.ago < 60 ? "только что" : Math.floor(e.ago / 60) + " мин"}
        </span>
      ))}
    </p>
  );
}

/**
 * The screenshots that went to the coach: each one is here the moment it is taken, then with what was read. A read
 * scoreboard is half a window of text, so only a line about the latest shows until it is opened.
 */
function Shots({ list }: { list: NonNullable<LiveState["shots"]> }) {
  const reading = list.filter((s) => s.state === "reading").length;
  const last = list[list.length - 1];
  const line = (s: (typeof list)[number]) => s.text || (s.kind === "tab" ? "таблица принята" : "закуп принят");
  return (
    <details id="shots" className="card min-w-0 px-3 py-2 text-[13px]">
      <summary className="flex items-center gap-2">
        {reading > 0 ? (
          <>
            <span className="spinner" />
            <b aria-live="polite">Читаю скринов: {reading}</b>
          </>
        ) : (
          <span className={"w-3 shrink-0 " + MARKS[last.state][1]}>{MARKS[last.state][0]}</span>
        )}
        <span className="min-w-0 flex-1 truncate">
          <Rich text={line(last)} />
        </span>
        <span className="shrink-0 text-accent">скрины</span>
      </summary>
      <ul className="mt-2 grid max-h-[35vh] gap-1 overflow-y-auto">
        {list
          .slice(-6)
          .reverse()
          .map((s) => (
            <li key={s.id} className={"flex gap-2 " + MARKS[s.state][1]}>
              <span className="w-3 shrink-0">{MARKS[s.state][0] || "…"}</span>
              <span className="[overflow-wrap:anywhere]">
                <Rich text={line(s)} />
              </span>
            </li>
          ))}
      </ul>
    </details>
  );
}

export function groupExchanges(messages: ChatMessage[]) {
  const out: { question: ChatMessage; answer?: ChatMessage }[] = [];
  for (const m of messages) {
    if (m.role === "user" || !out.length) out.push({ question: m });
    else out[out.length - 1].answer = m;
  }
  return out;
}

export function questionLabel(q: ChatMessage) {
  if (q.text.startsWith("Я умер")) return "Ты умер";
  return q.text + (q.images ? ` · скринов: ${q.images}` : "");
}

/** One tap instead of typing in the middle of a fight. */
const CHIPS = ["Что делать?", "Чё собрать?", "Умер, что не так?"];

/** The question form keeps its own state: typing must not redraw the whole chat. */
const Composer = memo(function Composer({
  ready,
  locked,
  busy,
  online,
  compact,
  choosing,
  send,
  stop,
  fail,
}: {
  ready: boolean;
  locked: boolean;
  busy: boolean;
  online: boolean;
  compact?: boolean;
  choosing?: boolean;
  send: (message: string, images: string[]) => Promise<boolean>;
  stop: () => void;
  fail: (problem: string) => void;
}) {
  const [shots, setShots] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [over, setOver] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  // Not on a touch screen: there the focus would raise the keyboard over the answer.
  useEffect(() => {
    if (matchMedia("(pointer: fine)").matches) field.current?.focus();
  }, []);

  const add = async (files: Iterable<File>) => {
    const images = [...files].filter((f) => f.type.startsWith("image/"));
    if (!images.length) return;
    fail("");
    try {
      const ready = await Promise.all(images.map(shrink));
      setShots((list) => [...list, ...ready].slice(-4));
    } catch {
      fail("Не получилось прочитать картинку");
    }
  };
  useEffect(() => {
    const paste = (e: ClipboardEvent) => {
      const files = e.clipboardData?.files;
      if (!files?.length) return;
      e.preventDefault();
      add(files);
    };
    // Dropping anywhere on the page works: aiming at a small field mid-game does not.
    const drag = (e: DragEvent) => {
      e.preventDefault();
      setOver(e.type === "dragover");
      if (e.type === "drop") add(e.dataTransfer?.files ?? []);
    };
    addEventListener("paste", paste);
    addEventListener("dragover", drag);
    addEventListener("dragleave", drag);
    addEventListener("drop", drag);
    return () => {
      removeEventListener("paste", paste);
      removeEventListener("dragover", drag);
      removeEventListener("dragleave", drag);
      removeEventListener("drop", drag);
    };
  }, []);

  // The form empties at once. A failed or stopped question comes back, unless something new is there already.
  const submit = async (chip?: string) => {
    const message = (chip ?? text).trim();
    if (locked || !ready || (!message && !shots.length)) return;
    const own = shots;
    setShots([]);
    if (!chip) setText("");
    const images = choosing && !own.length ? await shotFromProgram() : own;
    if (await send(message, images)) return;
    setShots((list) => (list.length ? list : images));
    if (!chip) setText((typed) => typed || message);
  };

  return (
    <form
      className={"card grid gap-2.5 border-2 p-3 transition-colors " + (over ? "border-accent bg-accent-soft" : "")}
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <div className={compact ? "grid grid-cols-3 gap-2" : "flex flex-wrap gap-2"}>
        {(choosing ? ["Кого брать?"] : CHIPS).map((chip) => (
          <button
            key={chip}
            type="button"
            className={"btn min-h-[38px] " + (choosing ? "btn-primary col-span-3 grow " : "") + (compact ? "px-2 text-[13px] leading-tight" : "max-sm:px-3 max-sm:text-[13px]")}
            disabled={locked || !ready}
            onClick={() => submit(chip)}
          >
            {chip}
          </button>
        ))}
      </div>
      {shots.length > 0 && (
        <div className="flex flex-wrap gap-2 pt-1">
          <AnimatePresence>
            {shots.map((src, i) => (
              <motion.figure
                key={src.slice(-32) + i}
                initial={{ scale: 0.8, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                exit={{ scale: 0.8, opacity: 0 }}
                className="relative"
              >
                <img src={src} alt={"Скриншот " + (i + 1)} className="h-20 rounded-lg border border-line" />
                <button
                  type="button"
                  className="absolute -top-2 -right-2 grid h-7 w-7 place-items-center rounded-full bg-bad text-white"
                  aria-label="Убрать скриншот"
                  onClick={() => setShots(shots.filter((_, n) => n !== i))}
                >
                  <Icon name="close" size={14} />
                </button>
              </motion.figure>
            ))}
          </AnimatePresence>
        </div>
      )}
      <div className="flex flex-wrap items-end gap-2 sm:flex-nowrap">
        <label className="btn h-[46px] cursor-pointer" title="Прикрепить скрин">
          Скрин
          <input
            id="shot"
            type="file"
            accept="image/png,image/jpeg,image/webp"
            multiple
            className="sr-only"
            onChange={(e) => {
              add(e.target.files ?? []);
              e.target.value = "";
            }}
          />
        </label>
        <textarea
          id="livetext"
          className="field order-first max-h-32 min-h-[46px] basis-full resize-none [field-sizing:content] sm:order-none sm:basis-auto"
          rows={1}
          maxLength={2000}
          ref={field}
          value={text}
          placeholder={online ? "Кто душит, куда идти… Скрин: Ctrl+V" : "Вопрос или скрин: Ctrl+V"}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />
        {busy ? (
          <button id="stop" type="button" className="btn ml-auto h-[46px] whitespace-nowrap" onClick={stop}>
            Стоп
          </button>
        ) : (
          <button id="help" className="btn btn-primary ml-auto h-[46px] whitespace-nowrap" disabled={locked || !ready || (!text.trim() && !shots.length)}>
            Спросить
          </button>
        )}
      </div>
    </form>
  );
});

function Question({ q }: { q: ChatMessage }) {
  return (
    <p className="flex max-w-full items-baseline gap-2 justify-self-end rounded-2xl rounded-br-md bg-[linear-gradient(120deg,#4d74f0,#7c5cf0)] px-4 py-2 text-[14px] text-white">
      {q.clock != null && <span className="font-mono text-[12px] opacity-75">{q.clock < 0 ? "пики" : tm(q.clock)}</span>}
      <span className="[overflow-wrap:anywhere]">
        {q.text}
        {q.images ? ` · скринов: ${q.images}` : ""}
      </span>
    </p>
  );
}

/**
 * The last advice in full. Earlier ones of this match stay folded away: one screen, one answer. The window over the
 * game has them below instead, to scroll to: a death answers by itself and would take away what was being read.
 */
const Feed = memo(function Feed({ messages, compact }: { messages: ChatMessage[]; compact?: boolean }) {
  const [older, setOlder] = useState(false);
  const exchanges = groupExchanges(messages);
  const last = exchanges.pop();
  if (!last) return null;
  return (
    <div className="grid gap-4">
      <div className="grid gap-2">
        <Question q={last.question} />
        {last.answer && <Answer text={last.answer.text} big />}
      </div>
      {exchanges.length > 0 && (
        <div id="older" className="grid gap-3">
          {compact ? (
            <p className="border-t border-line pt-3 text-[13px] text-dim">Раньше в катке ({exchanges.length})</p>
          ) : (
            <button type="button" className="time justify-self-start text-[13px]" aria-expanded={older} onClick={() => setOlder(!older)}>
              {older ? "Скрыть прошлые советы" : `Раньше в катке (${exchanges.length})`}
            </button>
          )}
          {(older || compact) &&
            exchanges.reverse().map(({ question, answer }, i) => (
              <div key={exchanges.length - i} className="grid gap-2 opacity-80">
                <Question q={question} />
                {answer && <Answer text={answer.text} />}
              </div>
            ))}
        </div>
      )}
    </div>
  );
});

type Flight = { question: ChatMessage; images: string[]; answer: string; stage: string };

export default function Live({
  review,
  openAdvice,
  compact,
}: {
  review?: (key: string) => void;
  openAdvice?: (key: string) => void;
  /** The narrow window kept over the game: the question form and the last answer. */
  compact?: boolean;
}) {
  const [state, setState] = useState<LiveState | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [history, setHistory] = useState<LiveHistoryItem[]>([]);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [loaded, setLoaded] = useState<Record<string, ChatMessage[]>>({});
  const [flight, setFlight] = useState<Flight | null>(null);
  const [error, setError] = useState("");
  const [voice, setVoice] = useState(false);
  const sending = useRef(false);
  const seen = useRef("");
  const asked = useRef(0);
  const polling = useRef(0);
  const failed = useRef(0);
  const [lost, setLost] = useState(false);

  const say = (words: string) => speechSynthesis.speak(Object.assign(new SpeechSynthesisUtterance(words), { lang: "ru-RU" }));

  const loadHistory = () =>
    request<LiveHistoryItem[]>("/live/history")
      .then(setHistory)
      .catch(() => {});

  const refresh = useCallback(async () => {
    const turn = ++asked.current;
    const next = await request<LiveState>("/live/chat");
    // A slow reply must not bring back what a newer one already replaced ("new match", for one).
    if (turn !== asked.current) return;
    setState(next);
    const snapshot = JSON.stringify(next.messages);
    // The same conversation keeps the same array, so the answers on screen are left alone.
    if (!sending.current && snapshot !== seen.current) {
      seen.current = snapshot;
      setMessages(next.messages);
    }
  }, []);
  // Something is being written: look more often.
  const reading = state?.shots?.some((s) => s.state === "reading");
  // The window over the game has to show a screenshot as soon as it is taken.
  const active = Boolean(compact || flight || state?.busy || state?.asking || reading);
  useEffect(() => {
    refresh().catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    if (!compact) loadHistory();
  }, []);
  useEffect(() => {
    // With the voice on the player is in the game and the tab is out of sight: keep asking.
    const timer = setInterval(() => {
      // One at a time: on a slow link a new request every second would throw away every reply.
      // A request stuck for good is given up on after ten seconds.
      if (!(voice || !document.hidden) || Date.now() - polling.current < 10_000) return;
      polling.current = Date.now();
      refresh()
        .then(() => {
          failed.current = 0;
          setLost(false);
        })
        .catch(() => ++failed.current >= 3 && setLost(true))
        .finally(() => (polling.current = 0));
    }, active ? 1000 : 3000);
    return () => clearInterval(timer);
  }, [voice, active]);

  const togglePast = async (item: LiveHistoryItem) => {
    if (item.key) return openAdvice?.(item.key);
    if (expanded === item.match) return setExpanded(null);
    setExpanded(item.match);
    if (!loaded[item.match]) {
      try {
        const r = await request<{ messages: ChatMessage[] }>("/live/history?match=" + encodeURIComponent(item.match));
        setLoaded((prev) => ({ ...prev, [item.match]: r.messages }));
      } catch (e) {
        // Not remembered as empty: the next click asks again.
        setError((e as Error).message);
        setExpanded(null);
      }
    }
  };
  useEffect(() => {
    if (voice && state?.alert) say(state.alert.text);
  }, [state?.alert?.id]);
  // Answers nobody typed a question for: after a death or a hotkey screenshot. What it saw is not read out.
  const unprompted = state?.messages.filter((m) => m.auto).at(-1)?.text;
  useEffect(() => {
    if (voice && unprompted) say(unprompted.slice(Math.max(unprompted.search(/^\s*(СЕЙЧАС|КУПИТЬ)\s*:/m), 0)));
  }, [unprompted]);

  const send = useCallback(async (message: string, images: string[]) => {
    if (sending.current) return false;
    sending.current = true;
    setError("");
    const question: ChatMessage = { role: "user", text: message || "Что делать дальше?", images: images.length };
    setFlight({ question, images, answer: "", stage: images.length ? "look" : "think" });
    let got = "";
    try {
      await ask("/live/chat", { message, images }, (answer, lookingUp, stage) => {
        got = answer;
        setFlight((f) => f && { ...f, answer, stage: lookingUp ? "tool" : answer ? "" : (stage ?? f.stage) });
      });
    } catch (e) {
      setError((e as Error).message);
      got = "";
    }
    sending.current = false;
    await refresh().catch(() => {});
    setFlight(null);
    return Boolean(got);
  }, []);

  const post = useCallback(async (body: object) => {
    try {
      await request("/live/chat", true, body);
      setError("");
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  const stop = useCallback(() => post({ cancel: true }), []);

  const reviewHero = history.find((h) => h.key && h.key === state?.report)?.hero;
  const game = state?.game;
  const online = !lost && Boolean(game && state!.age! < 45);
  const busy = Boolean(flight || state?.busy);
  const stageLabel = (stage: string) =>
    stage === "look" ? "Читаю скрин" : stage === "tool" ? "Проверяю героев и предметы" : "Думаю";

  const chat = (
    <div className="grid min-w-0 content-start gap-3">
      <Composer
        ready={Boolean(state?.ready)}
        locked={busy}
        busy={busy}
        online={online}
        compact={compact}
        choosing={state?.choosing}
        send={send}
        stop={stop}
        fail={setError}
      />
      {state && !state.ready && (
        <p className="card p-4 text-[14px]">
          {state.provider === "gemini" ? (
            <>
              Нет входа в Gemini: на сервере выполни{" "}
              <code>{state.login_command || "docker compose exec -e HOME=/agy coach agy login --no-browser"}</code>.
            </>
          ) : (
            <>
              Нет входа в ChatGPT: на сервере выполни <code>docker compose exec coach pi</code> и набери{" "}
              <code>/login openai-codex</code>.
            </>
          )}
        </p>
      )}
      {online && Boolean(state?.gear?.length) && <EnemyGear list={state!.gear!} />}
      {Boolean(state?.shots?.length) && <Shots list={state!.shots!} />}
      {(lost || error || state?.problem) && (
        <p className="rounded-xl bg-bad/15 p-3 text-[14px] text-bad">
          {lost ? "Нет связи с тренером, всё ниже старое" : error || state?.problem}
        </p>
      )}
      <div aria-live="polite" className="grid gap-3">
        {!flight && state?.asking && (
          <div id="asking" className="grid gap-2">
            <Waiting label={state.asking} />
            {state.draft && <Answer text={state.draft} big />}
          </div>
        )}
        {flight && (
          <div className="grid gap-2">
            <Question q={flight.question} />
            {flight.images.length > 0 && (
              <div className="flex flex-wrap justify-end gap-2">
                {flight.images.map((src, i) => (
                  <img key={i} src={src} alt={"Отправлен скриншот " + (i + 1)} className="h-16 rounded-lg border border-line" />
                ))}
              </div>
            )}
            {flight.answer && <Answer text={flight.answer} big />}
            {(!flight.answer || flight.stage) && <Waiting label={stageLabel(flight.stage)} />}
          </div>
        )}
        {!flight && state?.busy && !state.asking && <Waiting label="Тренер отвечает" />}
        {/* While a question is on its way the window keeps what was said before under it. */}
        {(compact || !flight) && <Feed messages={messages} compact={compact} />}
      </div>
    </div>
  );

  // Only the Windows program has this: the page asks it to open its settings.
  const program = typeof window === "undefined" ? undefined : (window as Program).ipc;

  const small = compact ? " min-h-[34px] px-3 py-1 text-[13px]" : "";
  const head = (
    <div className="mb-3 flex flex-wrap items-center gap-2">
      {!compact && <h1 className="text-3xl font-extrabold tracking-tight">В игре</h1>}
      <span
        id="gsi"
        className={"flex items-center gap-2 rounded-full px-3 py-1 text-[13px] font-semibold " + (online || state?.picking ? "bg-good/15 text-good" : "bg-raised text-dim")}
      >
        <i className={"h-2 w-2 rounded-full " + (online || state?.picking ? "bg-good" : "bg-dim")} />
        {state?.picking
          ? "Выбор героев"
          : compact
          ? online ? "На связи" : game ? "Молчит" : "Нет Dota"
          : online ? "Dota на связи" : game ? "Dota молчит " + tm(state!.age!) : "Dota не подключена"}
      </span>
      <button
        id="voice"
        type="button"
        className={"btn ml-auto " + (voice ? "btn-primary" : "") + small}
        aria-pressed={voice}
        onClick={() => {
          // Browsers speak only after a click, so turning it on says something right away.
          if (!voice) say("Голос включён");
          setVoice(!voice);
        }}
      >
        {voice ? "Голос вкл" : "Голос выкл"}
      </button>
      {messages.length > 0 && !busy && (
        <button
          id="newgame"
          className={"btn" + small}
          onClick={() => confirm("Начать новую катку? Переписка этой сбросится.") && post({ reset: true })}
        >
          Новая катка
        </button>
      )}
      {compact && program && (
        <button
          id="window-settings"
          type="button"
          className={"btn" + small}
          aria-label="Настройки окна"
          title="Настройки окна"
          onClick={() => program.postMessage("settings")}
        >
          <Icon name="gear" />
        </button>
      )}
    </div>
  );

  const alert = state?.alert && (
    <p id="alert" role="alert" className="card mb-3 border-l-4 px-4 py-3 text-[18px] font-semibold" style={{ borderLeftColor: "var(--bad)" }}>
      <Rich text={state.alert.text} />
    </p>
  );

  // The program loads this page once and keeps it for days: a newer one on the server replaces it, but never in the
  // middle of something. A voice turned on would be lost, the browser wants a click for it.
  const build = useRef("");
  useEffect(() => {
    if (!compact || !state?.web) return;
    build.current ||= state.web;
    const field = document.getElementById("livetext") as HTMLTextAreaElement | null;
    const midway = busy || voice || state.asking || field?.value || document.querySelector("#live figure");
    if (build.current !== state.web && !midway) location.reload();
  }, [state, busy, voice]);

  // Tells the program that the page has loaded: without this word the program loads the page again the next time it is shown.
  useEffect(() => {
    if (compact) program?.postMessage("up");
  }, []);

  if (compact)
    return (
      <section id="live" aria-label="Помощь во время игры">
        {head}
        {alert}
        {chat}
        <p className="mt-3 text-center text-[12px] text-dim">Esc прячет окно</p>
      </section>
    );

  return (
    <section id="live" aria-label="Помощь во время игры">
      {head}
      {state?.report && !online && messages.length > 0 && (
        <button id="review" type="button" className="btn btn-primary mb-3" onClick={() => review?.(state.report!)}>
          Разобрать катку{reviewHero ? " на " + reviewHero : ""} с тренером
        </button>
      )}
      {alert}

      <div className="grid items-start gap-4 xl:grid-cols-[1.5fr_1fr]">
        {chat}

        <aside className="grid gap-3">
          <section id="known" className="card grid gap-3 p-4">
            <h2 className="font-semibold">Что игра уже прислала</h2>
            {game ? (
              <Known game={game} />
            ) : (
              <p className="text-[14px] text-dim">
                Пока ничего. Когда подключишь Dota и зайдёшь в матч, тут появятся твой герой, предметы, золото и время.
              </p>
            )}
          </section>

          {Boolean(state?.habits.length) && (
            <section id="habits" className="card grid gap-3 p-4">
              <h2 className="font-semibold">Твои повторяющиеся ошибки</h2>
              {state!.habits.map((h) => (
                <div key={h.id} className="border-l-4 border-bad pl-3">
                  <b className="block text-[14px]">
                    <Rich text={h.title} />
                  </b>
                  <span className="block text-[13px] text-dim">{h.stat}</span>
                </div>
              ))}
              <p className="text-[12px] text-dim">Посчитано по повторам.</p>
            </section>
          )}

          {history.length > 0 && (
            <details id="past-games" className="card min-w-0 p-4">
              <summary className="font-semibold">Прошлые катки</summary>
              <div className="mt-3 grid gap-1.5">
                {history.map((item) => {
                  const isOpen = expanded === item.match;
                  const ex = isOpen ? groupExchanges(loaded[item.match] ?? []) : [];
                  return (
                    <div key={item.match} className="min-w-0 rounded-xl bg-raised/70">
                      <button
                        type="button"
                        onClick={() => togglePast(item)}
                        className="flex w-full min-w-0 items-center gap-2.5 rounded-xl px-3 py-2 text-left transition-colors hover:bg-raised"
                      >
                        {item.unit && (
                          <Img src={portrait(item.unit)} className="h-8 w-12 shrink-0 rounded-md object-cover" />
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[14px] font-semibold">
                            {item.hero ?? (item.match === "unfiled" ? "Без номера матча" : "Матч № " + item.match)}
                          </div>
                          <div className="text-[12px] text-dim">
                            {dateOf(item.date, false)} · {item.exchanges}{" "}
                            {plural(item.exchanges, "совет", "совета", "советов")}
                          </div>
                        </div>
                        <span className="shrink-0 text-[12px] font-semibold text-accent">
                          {item.key ? "Открыть" : isOpen ? "Скрыть" : "Показать"}
                        </span>
                      </button>
                      {isOpen && (
                        <div className="grid gap-3 border-t border-line px-3 py-3">
                          {!loaded[item.match] ? (
                            <div className="skeleton h-10" />
                          ) : (
                            ex.map(({ question, answer }, i) => (
                              <div key={i} className="grid min-w-0 gap-1.5">
                                <div className="flex flex-wrap items-center gap-2 text-[13px]">
                                  <span className="rounded bg-card px-1.5 py-0.5 font-mono text-[12px] text-dim">
                                    {question.clock != null && question.clock >= 0 ? tm(question.clock) : "Пики"}
                                  </span>
                                  <span className={question.text.startsWith("Я умер") ? "font-semibold text-bad" : "font-medium"}>
                                    {questionLabel(question)}
                                  </span>
                                </div>
                                {answer && <Answer text={answer.text} />}
                              </div>
                            ))
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </details>
          )}

          <details id="setup" open={Boolean(state && !game && !history.length)}>
            <summary className="font-semibold text-dim">Настройка: Dota и окно поверх игры</summary>
            <div className="mt-3 grid gap-3">
          {state?.overlay && (
            <details id="overlay-help" className="card p-4">
              <summary className="font-semibold">Окно поверх игры (Windows)</summary>
              <ol className="mt-3 grid list-decimal gap-2 pl-5 text-[14px]">
                <li>
                  <a className="time" href="/live/DotaCoach.exe" download>
                    Скачай DotaCoach.exe
                  </a>{" "}
                  и запусти. Это один файл, ставить ничего не надо. Если Windows спросит, «Подробнее» → «Выполнить в любом
                  случае».
                </li>
                <li>
                  В настройках Dota включи режим «окно без рамки», иначе окно не покажется поверх игры.
                </li>
                <li>
                  <code>F8</code> открывает тренера, <code>Esc</code> прячет. В настройках окна (шестерёнка справа сверху или значок у
                  часов) проверь, те ли куски экрана снимаются, и поменяй клавиши.
                </li>
                <li>
                  Кликни в игре на портрет героя сверху: тренер запомнит его закуп. Подержи <code>Tab</code>: запомнит таблицу.
                </li>
              </ol>
              <p className="mt-2 text-[13px] text-dim">
                Программа только смотрит на экран: в игру не встраивается и ничего в ней не нажимает.
              </p>
            </details>
          )}

          <details className="card p-4">
            <summary className="font-semibold">Как подключить Dota</summary>
            {state?.overlay && (
              <p className="mt-2 text-[13px] text-dim">
                Если запускаешь DotaCoach.exe, делать это не надо: программа сама кладёт файл и добавляет параметр запуска.
              </p>
            )}
            <ol className="mt-3 grid list-decimal gap-2 pl-5 text-[14px]">
              <li>
                <a id="cfg" className="time" href="/live/config" download>
                  Скачай файл настройки
                </a>
              </li>
              <li>
                Положи его в папку игры (создай <code>gamestate_integration</code>, если нет):
                <code className="mt-1 block rounded-lg bg-bg p-2 text-[12px] break-all select-all">
                  steamapps\common\dota 2 beta\game\dota\cfg\gamestate_integration
                </code>
              </li>
              <li>
                В Steam открой свойства Dota 2 и добавь параметр запуска{" "}
                <code className="select-all">-gamestateintegration</code>
              </li>
              <li>Перезапусти Dota и зайди в матч или лобби.</li>
            </ol>
            <p className="mt-2 text-[13px] text-dim">
              Это встроенная функция Dota: игра сама отправляет данные о твоём герое. В игру ничего не внедряется.
            </p>
          </details>
            </div>
          </details>
        </aside>
      </div>
    </section>
  );
}
