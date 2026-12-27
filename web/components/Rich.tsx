"use client";
import { useEffect, useMemo, useState } from "react";
import { request } from "@/lib/api";
import { noLinks } from "@/lib/format";
import { cut } from "@/lib/names";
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

const sets = new WeakMap<Record<string, string>, Set<string>>();
/** Everything that gets a picture, built once for all the answers on the page. */
function known(names: Record<string, string>) {
  let set = sets.get(names);
  if (!set) sets.set(names, (set = new Set([...Object.keys(names), ...Object.keys(ALIASES).filter((a) => names[ALIASES[a]])])));
  return set;
}

/** A coach's answer with a picture before every hero or item it mentions. Times stay clickable. */
export default function Rich({ text, open }: { text: string; open?: (t: number) => void }) {
  const [names, setNames] = useState<Record<string, string>>({});
  useEffect(() => {
    dictionary().then(setNames);
  }, []);
  const plain = (part: string, key: number) => (open ? <Timed key={key} text={part} open={open} /> : part);
  const shown = noLinks(text);
  const parts = useMemo(() => cut(shown, known(names)), [shown, names]);
  return (
    <>
      {parts.map((part, i) =>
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
