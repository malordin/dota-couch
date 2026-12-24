"use client";
import { useEffect, useMemo, useState } from "react";
import { request } from "@/lib/api";
import { noLinks } from "@/lib/format";
import { Img, Timed } from "./ui";

/** Short forms players and the coach still write. */
const ALIASES: Record<string, string> = {
  BKB: "Black King Bar",
  MKB: "Monkey King Bar",
  Manta: "Manta Style",
  Blink: "Blink Dagger",
  Shiva: "Shiva's Guard",
};

let loading: Promise<Record<string, string>> | undefined;
/** Names of heroes and items with their pictures, fetched once per page. */
const dictionary = () => (loading ??= request<Record<string, string>>("/live/names").catch(() => ((loading = undefined), {})));

/** A coach's answer with a picture before every hero or item it mentions. Times stay clickable. */
export default function Rich({ text, open }: { text: string; open?: (t: number) => void }) {
  const [names, setNames] = useState<Record<string, string>>({});
  useEffect(() => {
    dictionary().then(setNames);
  }, []);
  const pattern = useMemo(() => {
    const known = [...Object.keys(names), ...Object.keys(ALIASES).filter((a) => names[ALIASES[a]])];
    if (!known.length) return null;
    // Longest first, so "Blink Dagger" wins over "Blink".
    const list = known.sort((a, b) => b.length - a.length).map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    return new RegExp("(?<![A-Za-z])(" + list.join("|") + ")(?![A-Za-z])", "g");
  }, [names]);

  const plain = (part: string, key: number) => (open ? <Timed key={key} text={part} open={open} /> : part);
  const shown = noLinks(text);
  if (!pattern) return <>{plain(shown, 0)}</>;
  return (
    <>
      {shown.split(pattern).map((part, i) =>
        i % 2 ? (
          <span key={i} className="font-semibold whitespace-nowrap">
            <Img src={names[ALIASES[part] ?? part]} className="mr-1 inline-block h-[1.25em] w-auto rounded align-[-0.25em]" />
            {part}
          </span>
        ) : (
          plain(part, i)
        ),
      )}
    </>
  );
}
