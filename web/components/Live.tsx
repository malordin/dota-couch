"use client";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { ask, request, type ChatMessage, type LiveGame, type LiveHistoryItem, type LiveState } from "@/lib/api";
import { dateOf, fmt, plural, portrait, tm } from "@/lib/format";
import Rich from "./Rich";
import { Icon, Img } from "./ui";

const ITEM = "https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/items/";
const BLOCKS: [string, string, string][] = [
  ["ВИЖУ", "Вижу на скринах", "var(--dim)"],
  ["СЕЙЧАС", "Сейчас", "var(--good)"],
  ["БРАТЬ", "Брать", "var(--good)"],
  ["НЕ БРАТЬ", "Не брать", "var(--bad)"],
  ["ПЛАН НА ИГРУ", "План на игру", "var(--accent)"],
  ["КУПИТЬ", "Купить", "var(--accent)"],
  ["СЛЕДУЮЩИЕ 5 МИНУТ", "Следующие 5 минут", "var(--good)"],
  ["ОПАСАЙСЯ", "Опасайся", "var(--bad)"],
];

/** Screenshots are scaled down in the browser: enough to read item icons, quick to send. */
async function shrink(file: File) {
  const image = await createImageBitmap(file);
  const scale = Math.min(1, 2560 / image.width);
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(image.width * scale);
  canvas.height = Math.round(image.height * scale);
  canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.92);
}

const BLOCK_RE = /^\s*(ВИЖУ|СЕЙЧАС|НЕ БРАТЬ|БРАТЬ|ПЛАН НА ИГРУ|КУПИТЬ|СЛЕДУЮЩИЕ 5 МИНУТ|ОПАСАЙСЯ)\s*:\s*/m;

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
export function Answer({ text, big, open }: { text: string; big?: boolean; open?: (t: number) => void }) {
  const { lead, blocks } = parseBlocks(text);
  if (!blocks.length)
    return (
      <p className={"card p-4 whitespace-pre-wrap [overflow-wrap:anywhere] " + (big ? "text-[17px]" : "text-[14px]")}>
        <Rich text={text} open={open} />
      </p>
    );
  return (
    <div className="grid gap-2">
      {lead && (
        <p className="px-1 whitespace-pre-wrap [overflow-wrap:anywhere]">
          <Rich text={lead} open={open} />
        </p>
      )}
      {blocks.map(({ head, title, color, text: body }) => (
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
      ))}
    </div>
  );
}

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

export default function Live({ review, openAdvice }: { review: (key: string) => void; openAdvice: (key: string) => void }) {
  const [state, setState] = useState<LiveState | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [history, setHistory] = useState<LiveHistoryItem[]>([]);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [loaded, setLoaded] = useState<Record<string, ChatMessage[]>>({});
  const [shots, setShots] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [looking, setLooking] = useState(false);
  const [error, setError] = useState("");
  const [over, setOver] = useState(false);
  const [voice, setVoice] = useState(false);
  const sending = useRef(false);

  const say = (words: string) => speechSynthesis.speak(Object.assign(new SpeechSynthesisUtterance(words), { lang: "ru-RU" }));

  const loadHistory = () =>
    request<LiveHistoryItem[]>("/live/history")
      .then(setHistory)
      .catch(() => {});

  const refresh = async () => {
    const next = await request<LiveState>("/live/chat");
    setState(next);
    if (!sending.current) setMessages(next.messages);
  };
  useEffect(() => {
    refresh().catch((e) => setError(e.message));
    loadHistory();
    // With the voice on the player is in the game and the tab is out of sight: keep asking.
    const timer = setInterval(() => (voice || !document.hidden) && refresh().catch(() => {}), 3000);
    return () => clearInterval(timer);
  }, [voice]);

  const togglePast = async (item: LiveHistoryItem) => {
    if (item.key) return openAdvice(item.key);
    if (expanded === item.match) return setExpanded(null);
    setExpanded(item.match);
    if (!loaded[item.match]) {
      const r = await request<{ messages: ChatMessage[] }>("/live/history?match=" + encodeURIComponent(item.match)).catch(() => ({ messages: [] }));
      setLoaded((prev) => ({ ...prev, [item.match]: r.messages }));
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

  const add = async (files: Iterable<File>) => {
    const images = [...files].filter((f) => f.type.startsWith("image/"));
    if (!images.length) return;
    setError("");
    try {
      const ready = await Promise.all(images.map(shrink));
      setShots((list) => [...list, ...ready].slice(-4));
    } catch {
      setError("Не получилось прочитать картинку");
    }
  };
  useEffect(() => {
    const paste = (e: ClipboardEvent) => {
      const files = e.clipboardData?.files;
      if (!files?.length) return;
      e.preventDefault();
      add(files);
    };
    addEventListener("paste", paste);
    return () => removeEventListener("paste", paste);
  }, []);

  const send = async () => {
    const message = text.trim();
    if (sending.current || (!message && !shots.length)) return;
    sending.current = true;
    setBusy(true);
    setError("");
    const before = messages;
    const mine: ChatMessage = { role: "user", text: message || "Что делать дальше?", images: shots.length };
    setMessages([...before, mine]);
    try {
      await ask("/live/chat", { message, images: shots }, (answer, lookingUp) => {
        if (lookingUp) setLooking(true);
        if (answer) setMessages([...before, mine, { role: "coach", text: answer }]);
      });
      setShots([]);
      setText("");
    } catch (e) {
      // The screenshots stay, so the question can be sent again with one click.
      setError((e as Error).message);
      setMessages(before);
    }
    sending.current = false;
    setBusy(false);
    setLooking(false);
    refresh().catch(() => {});
    loadHistory();
  };

  const reset = async () => {
    try {
      await request("/live/chat", true, { reset: true });
      setShots([]);
      setText("");
      setError("");
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const game = state?.game;
  const online = Boolean(game && state!.age! < 45);
  // Newest first: during a match there is no time to scroll to the answer.
  const pairs: ChatMessage[][] = [];
  for (const m of messages) m.role === "user" || !pairs.length ? pairs.push([m]) : pairs.at(-1)!.push(m);
  pairs.reverse();

  return (
    <section
      id="live"
      aria-label="Помощь во время игры"
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node) && setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        add(e.dataTransfer.files);
      }}
    >
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <h1 className="text-3xl font-extrabold tracking-tight">В игре</h1>
        <span
          id="gsi"
          className={"flex items-center gap-2 rounded-full px-3 py-1 text-[13px] font-semibold " + (online ? "bg-good/15 text-good" : "bg-raised text-dim")}
        >
          <i className={"h-2 w-2 rounded-full " + (online ? "bg-good" : "bg-dim")} />
          {online ? "Dota на связи" : game ? "Dota молчит " + tm(state!.age!) : "Dota не подключена"}
        </span>
        <button
          id="voice"
          type="button"
          className={"btn ml-auto " + (voice ? "btn-primary" : "")}
          aria-pressed={voice}
          onClick={() => {
            // Browsers speak only after a click, so turning it on says something right away.
            if (!voice) say("Голос включён");
            setVoice(!voice);
          }}
        >
          {voice ? "Голос вкл" : "Голос выкл"}
        </button>
        {(messages.length > 0 || shots.length > 0) && !busy && (
          <button id="newgame" className="btn" onClick={reset}>
            Новая катка
          </button>
        )}
      </div>

      {state?.report && !online && messages.length > 0 && (
        <button id="review" type="button" className="btn btn-primary mb-4" onClick={() => review(state.report!)}>
          Разобрать эту катку с тренером
        </button>
      )}

      {state?.alert && (
        <p id="alert" role="alert" className="card mb-4 border-l-4 px-4 py-3 text-[18px] font-semibold" style={{ borderLeftColor: "var(--bad)" }}>
          <Rich text={state.alert.text} />
        </p>
      )}

      <div className="grid items-start gap-4 xl:grid-cols-[1.5fr_1fr]">
        <div className="grid min-w-0 gap-3">
          <form
            className={"card grid gap-3 border-2 border-dashed p-4 transition-colors " + (over ? "border-accent bg-accent-soft" : "")}
            onSubmit={(e) => {
              e.preventDefault();
              send();
            }}
          >
            {shots.length ? (
              <div className="flex flex-wrap gap-2">
                <AnimatePresence>
                  {shots.map((src, i) => (
                    <motion.figure
                      key={src.slice(-32) + i}
                      initial={{ scale: 0.8, opacity: 0 }}
                      animate={{ scale: 1, opacity: 1 }}
                      exit={{ scale: 0.8, opacity: 0 }}
                      className="relative"
                    >
                      <img src={src} alt={"Скриншот " + (i + 1)} className="h-28 rounded-lg border border-line" />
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
            ) : (
              <label className="grid cursor-pointer place-items-center gap-1 py-4 text-center">
                <b className="text-[19px]">Сделай скрин и нажми Ctrl+V</b>
                <span className="text-[14px] text-dim">
                  {online
                    ? "Своего героя и предметы я уже вижу. Нужны враги: таблица по Tab и их предметы."
                    : "В матче: таблица по Tab, твои предметы и предметы врагов. На драфте: экран выбора героев."}
                </span>
                <span className="text-[13px] text-accent">или выбери файл</span>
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
            )}
            <div className="flex items-end gap-2">
              <textarea
                id="livetext"
                className="field max-h-32 min-h-[46px] resize-none [field-sizing:content]"
                rows={1}
                maxLength={2000}
                autoFocus
                value={text}
                placeholder="Что не так? Например: нас сносит Drow (можно пусто)"
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    send();
                  }
                }}
              />
              <button id="help" className="btn btn-primary h-[46px] whitespace-nowrap" disabled={busy || !state?.ready || (!text.trim() && !shots.length)}>
                Что делать?
              </button>
            </div>
          </form>

          {state && !state.ready && (
            <p className="card p-4 text-[14px]">
              Нет входа в ChatGPT: на сервере выполни <code>docker compose exec coach pi</code> и набери{" "}
              <code>/login openai-codex</code>.
            </p>
          )}
          {(error || state?.problem) && <p className="rounded-xl bg-bad/15 p-3 text-[14px] text-bad">{error || state?.problem}</p>}
          {state?.asking && (
            <p id="asking" role="status" className="card flex items-center gap-3 p-4">
              <span className="spinner" />
              {state.asking}
            </p>
          )}

          <div aria-live="polite" className="grid gap-4">
            {pairs.map(([question, answer], n) => (
              <div key={pairs.length - n} className={"grid gap-2 " + (n ? "opacity-70" : "")}>
                <p className="justify-self-end rounded-2xl rounded-br-md bg-[linear-gradient(120deg,#4d74f0,#7c5cf0)] px-4 py-2 text-[14px] text-white">
                  {question.text}
                  {question.images ? ` · скринов: ${question.images}` : ""}
                </p>
                {answer ? (
                  <Answer text={answer.text} big={!n} />
                ) : (
                  n === 0 &&
                  (busy || state?.busy) && (
                    <p className="card flex items-center gap-3 p-4">
                      <span className="spinner" />
                      {looking ? "Проверяю героев, предметы и мету" : "Смотрю скрины и думаю"}
                    </p>
                  )
                )}
              </div>
            ))}
          </div>
        </div>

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
              <p className="text-[12px] text-dim">Посчитано по повторам. Тренер напомнит о них по ходу игры.</p>
            </section>
          )}

          {history.length > 0 && (
            <section id="past-games" className="card grid min-w-0 gap-2 p-4">
              <h2 className="font-semibold">Прошлые катки</h2>
              <div className="grid gap-1.5">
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
            </section>
          )}

          <details id="hotkey" className="card p-4">
            <summary className="font-semibold">Скрин одной клавишей</summary>
            <ol className="mt-3 grid list-decimal gap-2 pl-5 text-[14px]">
              <li>
                Поставь бесплатную программу ShareX на компьютер с игрой и{" "}
                <a id="sharex" className="time" href="/live/sharex" download>
                  скачай настройку
                </a>
                . Открой файл двойным щелчком и подтверди.
              </li>
              <li>
                В ShareX открой «Hotkey settings», добавь клавишу (например F8) с задачей «Capture entire screen».
              </li>
              <li>
                В настройках этой клавиши (шестерёнка) оставь после снимка только «Upload image to host», а получателем
                выбери Custom image uploader «Dota Coach».
              </li>
              <li>В игре держи Tab или кликни на врага и жми клавишу. Ответ появится здесь.</li>
            </ol>
            <p className="mt-2 text-[13px] text-dim">
              Если приходит чёрный кадр, включи в настройках Dota режим «окно без рамки».
            </p>
          </details>

          <details className="card p-4" open={state ? !game : false}>
            <summary className="font-semibold">Как подключить Dota</summary>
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
        </aside>
      </div>
    </section>
  );
}
