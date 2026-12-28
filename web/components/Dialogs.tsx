"use client";
import { useEffect, useRef, useState } from "react";
import type { Status } from "@/lib/api";
import { plural } from "@/lib/format";
import { Icon } from "./ui";

type LimitWindow = { used: number; minutes: number; resetsAt: number };
type LimitsData = {
  plan: string;
  windows: LimitWindow[];
  resets: { count: number; expiresAt: number | null };
  at?: number;
};
type ModelState = {
  provider: "astra" | "gemini";
  signed_in: boolean;
  login_command: string;
};
type GeminiWindow = { remaining: number; used: number; minutes: number; resetsAt: number | null };
type GeminiLimits = { windows: GeminiWindow[]; at?: number };
type ActivityEvent = {
  t: number;
  kind: string;
  match?: number | null;
  hero?: string | null;
  won?: boolean | null;
};
type ActivityAccount = {
  account: number | string;
  name: string | null;
  first_seen: number | null;
  last_seen: number | null;
  events: ActivityEvent[];
};

const MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

type Friend = { account: number; name: string | null };
type Friends = { pending: Friend[]; friends: Friend[] };

function localWhen(ts: number) {
  const d = new Date(ts * 1000);
  const now = new Date();
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const today =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate();
  return today ? `в ${hh}:${mm}` : `${d.getDate()} ${MONTHS[d.getMonth()]} в ${hh}:${mm}`;
}

function windowLabel(minutes: number) {
  if (minutes === 300) return "На 5 часов";
  if (minutes === 10080) return "На неделю";
  if (minutes >= 1440 && minutes % 1440 === 0) return `На ${minutes / 1440} дн.`;
  if (minutes >= 60 && minutes % 60 === 0) return `На ${minutes / 60} ч`;
  return `На ${minutes} мин`;
}

function seenText(ts: number | null) {
  if (!ts) return "даты нет";
  const diff = Math.max(0, Math.floor(Date.now() / 1000) - ts);
  if (diff < 60) return "был только что";
  if (diff < 3600) return `был ${Math.floor(diff / 60)} мин назад`;
  if (diff < 86400) return `был ${Math.floor(diff / 3600)} ч назад`;
  return `был ${localWhen(ts)}`;
}

function eventText(ev: ActivityEvent) {
  if (ev.kind === "match") {
    const res = ev.won === true ? ", победа" : ev.won === false ? ", поражение" : "";
    return ev.hero ? `открыл катку: ${ev.hero}${res}` : "открыл катку";
  }
  if (ev.kind === "replay") return "смотрел повтор";
  if (ev.kind === "review") return "запустил разбор";
  if (ev.kind === "chat") return "спросил тренера";
  if (ev.kind === "live") return "спросил тренера в игре";
  if (ev.kind === "game") return "играл с подсказками";
  return "заходил на сайт";
}

function Dialog({ title, close, children }: { title: string; close: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
    // The field to type in, or the window itself, so the close button doesn't open with a focus ring.
    (ref.current?.querySelector<HTMLElement>("[data-autofocus]") ?? ref.current)?.focus();
  }, []);
  return (
    <dialog ref={ref} tabIndex={-1} onClose={close} onClick={(e) => e.target === ref.current && ref.current.close()}>
      <div className="dialog-head flex items-center justify-between gap-3">
        <h2 className="text-xl font-bold">{title}</h2>
        <button
          className="close grid h-10 w-10 place-items-center rounded-xl text-dim transition-colors hover:bg-raised hover:text-ink"
          aria-label="Закрыть"
          onClick={() => ref.current?.close()}
        >
          <Icon name="close" />
        </button>
      </div>
      {children}
    </dialog>
  );
}

export function Import({ close, add }: { close: () => void; add: (id: string, player: string) => void }) {
  return (
    <Dialog title="Добавить матч" close={close}>
      <form
        className="grid gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          close();
          // A pasted OpenDota or Dotabuff link works too: the id is its long number.
          add(String(data.get("mid")).match(/\d{6,12}|\d+/)![0], String(data.get("player")).trim());
        }}
      >
        <label className="grid gap-1.5">
          ID матча или ссылка на него
          <input name="mid" className="field" data-autofocus pattern=".*[0-9].*" required autoComplete="off" />
        </label>
        <details>
          <summary>Игра другого игрока</summary>
          <label className="mt-2 grid gap-1.5">
            Герой или ник
            <input name="player" className="field" maxLength={80} placeholder="Пусто: твой герой" />
          </label>
        </details>
        <button className="btn btn-primary">Загрузить повтор</button>
      </form>
    </Dialog>
  );
}

export const historyText = (r: Status | null) =>
  !r || r.profile === null
    ? "Проверяю историю…"
    : r.profile === -1
      ? "OpenDota не отвечает. Повторим автоматически."
      : r.private && !r.profile
        ? "OpenDota не видит историю. Для автоматической загрузки включи в Dota 2 «Общедоступная история матчей» и нажми «Обновить». Матчи станут видны и другим сервисам."
        : r.profile
          ? "Доступно последних игр: " + r.profile + ". Проверяю каждые 15 минут."
          : "OpenDota пока не вернула матчи. Можно добавить игру по ID.";

export function Profile({
  status,
  close,
  call,
  onModel,
}: {
  status: Status | null;
  close: () => void;
  call: (op: "sync" | "login" | "logout") => void;
  onModel?: () => void;
}) {
  const d = status?.device;
  const viaGate = typeof document !== "undefined" && /(?:^|;\s*)gate=1(?:;|$)/.test(document.cookie);
  const [limits, setLimits] = useState<LimitsData | "error" | null>(null);
  const [model, setModel] = useState<ModelState | null>(null);
  const [geminiLimits, setGeminiLimits] = useState<GeminiLimits | "error" | null>(null);
  const [switching, setSwitching] = useState(false);
  const [modelError, setModelError] = useState("");
  const [activity, setActivity] = useState<ActivityAccount[] | null>(null);
  // Null where the server has no such thing: everybody but the owner.
  const [friends, setFriends] = useState<Friends | null>(null);
  const [friendError, setFriendError] = useState("");

  useEffect(() => {
    const ac = new AbortController();
    fetch("/personal/limits", { signal: ac.signal })
      .then(async (r): Promise<LimitsData | "error" | null> => {
        if (r.status === 404) return null;
        if (!r.ok) return "error";
        return (await r.json()) as LimitsData;
      })
      .then((data) => {
        if (!ac.signal.aborted) setLimits(data);
      })
      .catch(() => {
        if (!ac.signal.aborted) setLimits("error");
      });

    fetch("/personal/model", { signal: ac.signal })
      .then((r) => (r.ok ? (r.json() as Promise<ModelState>) : null))
      .then((data) => {
        if (ac.signal.aborted || !data) return;
        setModel(data);
        if (data.signed_in) {
          fetch("/personal/model/limits", { signal: ac.signal })
            .then(async (r): Promise<GeminiLimits | "error"> => {
              if (!r.ok) return "error";
              return (await r.json()) as GeminiLimits;
            })
            .then((gl) => {
              if (!ac.signal.aborted) setGeminiLimits(gl);
            })
            .catch(() => {
              if (!ac.signal.aborted) setGeminiLimits("error");
            });
        }
      })
      .catch(() => {});

    fetch("/personal/activity", { signal: ac.signal })
      .then((r) => (r.ok ? (r.json() as Promise<{ accounts: ActivityAccount[] }>) : null))
      .then((data) => {
        if (!ac.signal.aborted && data && Array.isArray(data.accounts)) setActivity(data.accounts);
      })
      .catch(() => {});

    fetch("/personal/friends", { signal: ac.signal })
      .then((r) => (r.ok ? (r.json() as Promise<Friends>) : null))
      .then((data) => {
        if (!ac.signal.aborted) setFriends(data);
      })
      .catch(() => {});

    return () => ac.abort();
  }, []);

  const letIn = async (account: number, approve: boolean) => {
    setFriendError("");
    try {
      const r = await fetch("/personal/friends", {
        method: "POST",
        headers: { "X-Coach": "1", "Content-Type": "application/json" },
        body: JSON.stringify({ account, approve }),
      });
      if (r.ok) setFriends((await r.json()) as Friends);
      else setFriendError("Не получилось, попробуй ещё раз");
    } catch {
      setFriendError("Сервер недоступен");
    }
  };

  const pickModel = async (provider: "astra" | "gemini") => {
    if (!model || switching || model.provider === provider) return;
    if (provider === "gemini" && !model.signed_in) return;
    setSwitching(true);
    setModelError("");
    try {
      const r = await fetch("/personal/model", {
        method: "POST",
        headers: { "X-Coach": "1", "Content-Type": "application/json" },
        body: JSON.stringify({ provider }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setModelError(data.error || "Не удалось сменить модель");
      } else {
        setModel(data as ModelState);
        onModel?.();
      }
    } catch {
      setModelError("Сервер недоступен");
    }
    setSwitching(false);
  };

  return (
    <Dialog title={status?.name ?? "Профиль"} close={close}>
      <p className="text-[14px] text-dim">Dota ID {status?.account}</p>

      <section className="mt-4 border-t border-line pt-4">
        <div className="flex items-center justify-between">
          <h3 className="font-semibold">История матчей</h3>
          <button className="time" onClick={() => call("sync")}>
            Обновить
          </button>
        </div>
        <p id="history" className="my-2 text-[15px]">
          {historyText(status)} {status?.problem}
        </p>
        {status?.verified ? (
          <p className="text-good">Профиль подтверждён в Steam</p>
        ) : (
          <a id="steam" className="btn" href="/steam/start">
            Подтвердить профиль через Steam
          </a>
        )}
        <p className="mt-2 text-[13px] text-dim">
          Вход в Steam подтверждает твой ID. Для автоимпорта нужен открытый доступ к истории Dota 2. Иначе можно добавлять
          матчи вручную, не меняя приватность.
        </p>
      </section>

      {!viaGate && (
        <section className="mt-4 border-t border-line pt-4">
          <h3 className="mb-2 font-semibold">ChatGPT для разбора матча</h3>
          {d?.state === "ready" ? (
            <>
              <p className="mb-3 text-good">Codex подключён. Разбор запускается только по кнопке.</p>
              <button className="btn" onClick={() => confirm("Выйти из ChatGPT на сервере?") && call("logout")}>
                Выйти из ChatGPT
              </button>
            </>
          ) : d?.state === "starting" ? (
            <p className="flex items-center gap-3">
              <span className="spinner" /> Получаю код…
            </p>
          ) : d?.state === "code" ? (
            <>
              <p>Подтверди свой вход на сервере Dota Coach. Используй код только если сам начал подключение.</p>
              <div className="my-3 font-mono text-2xl font-bold tracking-widest">{d.code}</div>
              <a className="btn btn-primary" target="_blank" rel="noopener" href="https://auth.openai.com/codex/device">
                Открыть ChatGPT
              </a>
              <p className="mt-3 text-[13px] text-dim">
                Если вход по коду отключён, разреши его в настройках безопасности ChatGPT. Вернись сюда после подтверждения.
              </p>
            </>
          ) : (
            <>
              <p className="mb-3">
                {d?.state === "error" ? "Вход не завершён. Попробуй ещё раз. " : ""}
                Войди один раз на этом сервере. Разбор использует лимиты твоего тарифа.
              </p>
              <button className="btn btn-primary" onClick={() => call("login")}>
                Войти в ChatGPT
              </button>
            </>
          )}
        </section>
      )}

      {model && (
        <section className="mt-4 border-t border-line pt-4">
          <h3 className="mb-2 font-semibold">Модель тренера</h3>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              className={"btn " + (model.provider === "astra" ? "btn-primary" : "")}
              disabled={switching}
              onClick={() => pickModel("astra")}
            >
              Астра 6.3
            </button>
            <button
              type="button"
              className={"btn " + (model.provider === "gemini" ? "btn-primary" : "")}
              disabled={switching || !model.signed_in}
              onClick={() => pickModel("gemini")}
            >
              Gemini 4 neon
            </button>
          </div>
          {!model.signed_in ? (
            <div className="mt-3 text-[13px] text-dim">
              <p>Чтобы включить Gemini, один раз войди на сервере:</p>
              <code className="mt-1.5 block rounded-lg bg-bg p-2.5 text-[12px] text-ink break-all select-all">
                {model.login_command}
              </code>
            </div>
          ) : (
            <div className="mt-3">
              <h4 className="mb-2 text-[14px] font-medium">Квота Gemini</h4>
              {geminiLimits === null ? (
                <p className="text-[14px] text-dim">Проверяю квоту…</p>
              ) : geminiLimits === "error" ? (
                <p className="text-[14px] text-dim">Квоту сейчас не получить</p>
              ) : (
                <div className="grid gap-3">
                  {geminiLimits.windows.map((w) => {
                    const pct = Math.max(0, Math.min(100, w.used));
                    const low = w.used >= 80;
                    return (
                      <div key={w.minutes} className="min-w-0">
                        <div className="mb-1 flex flex-wrap items-baseline justify-between gap-x-2 text-[14px]">
                          <span className="font-medium">{windowLabel(w.minutes)}</span>
                          <span className={low ? "font-semibold text-bad" : "text-dim"}>
                            израсходовано {w.used}%
                          </span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-raised">
                          <div
                            className={"h-full rounded-full " + (low ? "bg-bad" : "bg-accent")}
                            style={{ width: pct + "%" }}
                          />
                        </div>
                        {w.resetsAt && (
                          <p className="mt-1 text-[12px] text-dim">обновится {localWhen(w.resetsAt)}</p>
                        )}
                      </div>
                    );
                  })}
                  {geminiLimits.at && <p className="text-[12px] text-dim">проверено {localWhen(geminiLimits.at)}</p>}
                </div>
              )}
            </div>
          )}
          {modelError && <p className="mt-2 text-[13px] text-bad">{modelError}</p>}
        </section>
      )}

      {limits && (
        <section className="mt-4 border-t border-line pt-4">
          <h3 className="mb-2 font-semibold">Квота Астры</h3>
          {limits === "error" ? (
            <p className="text-[14px] text-dim">Лимиты сейчас не получить</p>
          ) : (
            <div className="grid gap-3">
              {limits.windows.map((w) => {
                const pct = Math.max(0, Math.min(100, w.used));
                const high = w.used >= 80;
                return (
                  <div key={w.minutes} className="min-w-0">
                    <div className="mb-1 flex flex-wrap items-baseline justify-between gap-x-2 text-[14px]">
                      <span className="font-medium">{windowLabel(w.minutes)}</span>
                      <span className={high ? "font-semibold text-bad" : "text-dim"}>
                        израсходовано {w.used}%
                      </span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-raised">
                      <div
                        className={"h-full rounded-full " + (high ? "bg-bad" : "bg-accent")}
                        style={{ width: pct + "%" }}
                      />
                    </div>
                    <p className="mt-1 text-[12px] text-dim">обновится {localWhen(w.resetsAt)}</p>
                  </div>
                );
              })}
              {limits.resets.count > 0 && (
                <p className="text-[13px] text-good">
                  Есть бесплатный сброс: {limits.resets.count}
                  {limits.resets.expiresAt ? `, сгорит ${localWhen(limits.resets.expiresAt)}` : ""}
                </p>
              )}
              {limits.at && <p className="text-[12px] text-dim">проверено {localWhen(limits.at)}</p>}
            </div>
          )}
        </section>
      )}

      {friends !== null && (
        <section id="friends" className="mt-4 grid gap-2 border-t border-line pt-4">
          <h3 className="font-semibold">Кто просится и кого пустил</h3>
          {!friends.pending.length && !friends.friends.length && (
            <p className="text-[14px] text-dim">Заявок нет. Кореш заходит по ссылке через Steam, и заявка появляется тут.</p>
          )}
          {friends.pending.map((f) => (
            <div key={f.account} className="flex flex-wrap items-center gap-2 text-[14px]">
              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                {f.name || "ID " + f.account} <span className="text-dim">просится</span>
              </span>
              <button type="button" className="btn btn-primary" onClick={() => letIn(f.account, true)}>
                Пустить
              </button>
              <button type="button" className="btn" onClick={() => letIn(f.account, false)}>
                Отклонить
              </button>
            </div>
          ))}
          {friends.friends.map((f) => (
            <div key={f.account} className="flex flex-wrap items-center gap-2 text-[14px]">
              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{f.name || "ID " + f.account}</span>
              <button
                type="button"
                className="btn"
                onClick={() => confirm("Убрать доступ для " + (f.name || f.account) + "?") && letIn(f.account, false)}
              >
                Убрать
              </button>
            </div>
          ))}
          {friendError && <p className="text-[13px] text-bad">{friendError}</p>}
        </section>
      )}

      {activity !== null && (
        <section className="mt-4 border-t border-line pt-4">
          <details>
          <summary className="font-semibold">Что делали кореша</summary>
          <div className="mt-2">
          {activity.length === 0 ? (
            <p className="text-[14px] text-dim">Ещё не заходил с тех пор, как включили учёт</p>
          ) : (
            <div className="grid gap-4">
              {activity.map((acc) => {
                const week = Math.floor(Date.now() / 1000) - 7 * 86400;
                const recent7 = acc.events.filter((e) => e.t >= week);
                const visits = recent7.filter((e) => e.kind === "visit").length;
                const games = recent7.filter((e) => e.kind === "match").length;
                const reviews = recent7.filter((e) => e.kind === "review").length;
                const questions = recent7.filter((e) => e.kind === "chat" || e.kind === "live").length;
                const notable = acc.events.filter((e) => e.kind !== "visit");
                const feed = (notable.length ? notable : acc.events).slice(0, 10);
                return (
                  <div key={String(acc.account)} className="grid min-w-0 gap-2">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5">
                      <span className="font-medium [overflow-wrap:anywhere]">
                        {acc.name || `ID ${acc.account}`}
                      </span>
                      <span className="text-[13px] text-dim">{seenText(acc.last_seen)}</span>
                    </div>
                    <p className="text-[13px] text-dim">
                      За 7 дней: {visits} {plural(visits, "визит", "визита", "визитов")},{" "}
                      {games} {plural(games, "катка", "катки", "каток")} ·{" "}
                      {reviews} {plural(reviews, "разбор", "разбора", "разборов")},{" "}
                      {questions} {plural(questions, "вопрос", "вопроса", "вопросов")}
                    </p>
                    {feed.length > 0 && (
                      <ul className="grid gap-1 text-[13px]">
                        {feed.map((ev, idx) => (
                          <li
                            key={`${ev.t}-${ev.kind}-${idx}`}
                            className="flex min-w-0 items-baseline justify-between gap-2"
                          >
                            <span className="min-w-0 [overflow-wrap:anywhere]">{eventText(ev)}</span>
                            <span className="shrink-0 text-[12px] text-dim">{localWhen(ev.t)}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          </div>
          </details>
        </section>
      )}

      {viaGate && (
        <section className="mt-4 border-t border-line pt-4">
          <a className="btn" href="/auth/logout">
            Выйти
          </a>
        </section>
      )}
    </Dialog>
  );
}

export function Help({ close }: { close: () => void }) {
  return (
    <Dialog title="Как читать карту" close={close}>
      <div className="grid gap-3 text-[15px]">
        <p>
          На карте только участники эпизода. Зелёная рамка у твоей команды, красная у врагов, «ТЫ» это твой герой.
          Бледного врага твоя команда в этот момент не видела. Серый портрет с крестом: где герой погиб. «Вся карта»
          показывает всех, мини-карта в углу тоже, квадрат на ней это то, что сейчас на экране.
        </p>
        <p>
          Под портретом здоровье, светлая часть потеряна за последнюю секунду, ниже подписано СТАН, САЙЛ, МУТ или РУТ.
          Хвост за героем это откуда он пришёл. Над героем всплывает то, что он прожал. Радиусы эффектов
          приблизительные, иллюзии не показаны.
        </p>
        <p>
          Стрелка это удар: от кого к кому, цвет по стороне того, кто бьёт. Число у героя это сколько урона он получил
          от героев за последнюю секунду. Крипы, башни и призывы подписаны у того, кого они бьют. В левом нижнем углу кто кого убил.
        </p>
        <p>
          Пробел запускает повтор, стрелки прыгают между событиями. Строка в «Что произошло» открывает свой момент, а
          клик по линии матча под выбором драки открывает любую секунду.
        </p>
      </div>
    </Dialog>
  );
}
