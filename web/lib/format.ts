const CDN = "https://cdn.cloudflare.steamstatic.com/apps/dota2/";

export const fmt = (v: number) => Number(v).toLocaleString("ru-RU");

/** Game seconds to M:SS, or M:SS.cc */
export const tm = (x: number, ms = false) => {
  const n = Math.round(Math.max(0, x) * 100);
  return (
    Math.floor(n / 6000) +
    ":" +
    String(Math.floor(n / 100) % 60).padStart(2, "0") +
    (ms ? "." + String(n % 100).padStart(2, "0") : "")
  );
};

export const dateOf = (t: number, year = true) =>
  new Date(t * 1000).toLocaleDateString("ru-RU", {
    day: "numeric",
    month: "long",
    ...(year ? { year: "numeric" } : {}),
  });

const slug = (unit: string) => encodeURIComponent(unit.replace("npc_dota_hero_", ""));

export const portrait = (unit: string) => CDN + "images/dota_react/heroes/" + slug(unit) + ".png";
export const render = (unit: string, ext: "png" | "webm") =>
  CDN + "videos/dota_react/heroes/renders/" + slug(unit) + "." + ext;

/** Web search makes the model cite sites. Nobody reads links mid-fight, so they are cut out. */
export const noLinks = (text: string) =>
  text
    // A citation in brackets: ([site](url)) or several of them.
    .replace(/[ \t]*\(\s*(?:\[[^\]]*\]\(https?:\/\/[^)\s]*\)[\s,;]*)+\)/g, "")
    // Any other markdown link keeps its words.
    .replace(/\[([^\]]*)\]\(https?:\/\/[^)\s]*\)/g, "$1")
    // Half of a citation at the end, while the answer is still being written.
    .replace(/[ \t]*\(?\[[^\]\n]*(?:\](?:\([^)\n]*)?)?$/, "")
    .replace(/[ \t]*\(?https?:\/\/[^\s)]+\)?/g, "");

export const plural =(n: number, one: string, few: string, many: string) =>
  n % 10 === 1 && n % 100 !== 11
    ? one
    : n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14)
      ? few
      : many;
