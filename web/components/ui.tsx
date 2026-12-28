"use client";
import { animate, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { fmt, tm } from "@/lib/format";

const PATHS = {
  play: "M7 5L19 12L7 19Z",
  menu: "M4 7H20M4 12H20M4 17H20",
  close: "M6 6L18 18M18 6L6 18",
  plus: "M5 12H19M12 5V19",
  refresh: "M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5",
  sun: "M12 8a4 4 0 1 0 0 8a4 4 0 0 0 0-8ZM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M19 5l-1.5 1.5M6.5 17.5L5 19",
  moon: "M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z",
  chat: "M4 5h16v11H11l-5 4v-4H4Z",
  send: "M4 12L20 4L14 20L11 13Z",
  expand: "M9 4H4v5M15 4h5v5M4 15v5h5M15 20h5v-5",
  gear: "M12 9a3 3 0 1 0 0 6a3 3 0 0 0 0-6ZM10.3 3h3.4l.5 2.4 1.7 1 2.3-.8 1.7 3-1.8 1.6v2l1.8 1.6-1.7 3-2.3-.8-1.7 1-.5 2.4h-3.4l-.5-2.4-1.7-1-2.3.8-1.7-3 1.8-1.6v-2L4.1 8.6l1.7-3 2.3.8 1.7-1Z",
};

export function Icon({ name, size = 18, fill }: { name: keyof typeof PATHS; size?: number; fill?: boolean }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill={fill ? "currentColor" : "none"}
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="shrink-0"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}

export function TimeButton({ t, open, children }: { t: number; open: (t: number) => void; children?: React.ReactNode }) {
  return (
    <button className="time" onClick={() => open(Math.max(0, t))}>
      {children ?? tm(t)}
    </button>
  );
}

const SCORE_BEFORE =
  /(?:^|[\s(«"])(?:выиграли|проиграли|сч[ёе]т(?:ом)?|размен(?:ом)?|вели|уступали)\s+(?:драку\s+|файт\s+|матч\s+|игру\s+|со\s+сч[ёе]том\s+)?$/i;
const TIME_BEFORE = /(?:^|[\s(«"])(?:в|на|к|с|до|от|по|после|около|между)\s*$/i;
const RANGE_AFTER = /^\s*[-\u2013\u2014]\s*\d{1,3}:[0-5]\d\b/;

/** Turns every M:SS inside a text into a button that opens the replay there. */
export function Timed({
  text,
  open,
  score,
}: {
  text: string;
  open: (t: number) => void;
  score?: readonly [number, number];
}) {
  const skip = score ? new Set([`${score[0]}:${score[1]}`, `${score[1]}:${score[0]}`]) : null;
  const parts = text.split(/(\b\d{1,3}:[0-5]\d\b)/g);
  return parts.map((part, i) => {
    if (!(i % 2)) return part;
    const prev = parts[i - 1] ?? "";
    const next = parts[i + 1] ?? "";
    if (SCORE_BEFORE.test(prev)) return part;
    if (skip?.has(part) && !TIME_BEFORE.test(prev) && !RANGE_AFTER.test(next)) return part;
    const [m, s] = part.split(":").map(Number);
    return (
      <TimeButton key={i} t={m * 60 + s} open={open}>
        {part}
      </TimeButton>
    );
  });
}

/** A number that counts up when it appears or changes. */
export function CountUp({ value, suffix = "" }: { value: number; suffix?: string }) {
  const [shown, setShown] = useState(value);
  const from = useRef(0);
  const reduced = useReducedMotion();
  useEffect(() => {
    if (reduced) return setShown(value);
    const run = animate(from.current, value, {
      duration: 0.8,
      ease: "easeOut",
      onUpdate: (v) => {
        from.current = v;
        setShown(Math.round(v));
      },
    });
    return () => run.stop();
  }, [value, reduced]);
  return <>{fmt(shown) + suffix}</>;
}

/** Image that tries the next URL, then hides, when a CDN file is missing. */
export function Img({ src, className, alt = "" }: { src: string | string[]; className?: string; alt?: string }) {
  const list = typeof src === "string" ? [src] : src;
  const [n, setN] = useState(0);
  useEffect(() => setN(0), [list[0]]);
  if (n >= list.length) return <span className={className + " inline-block bg-raised"} />;
  return <img src={list[n]} alt={alt} className={className} onError={() => setN(n + 1)} loading="lazy" />;
}
