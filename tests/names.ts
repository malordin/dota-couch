// Which words of an answer get a picture. Run: bun tests/names.ts
import { cut } from "../web/lib/names";

const known = new Set(["Blink", "Blink Strike", "Power Treads", "Riki", "Eul's Scepter of Divinity", "E.M.P.", "BKB"]);
const found = (text: string) => cut(text, known).filter((_, i) => i % 2);
const same = (got: unknown, want: unknown, why: string) => {
  if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${why}: ${JSON.stringify(got)}`);
};

same(found("Blink Strike на отход, потом Blink и Power Treads."), ["Blink Strike", "Blink", "Power Treads"], "the longest name wins");
same(found("Бери Eul's Scepter of Divinity, жди E.M.P. от него."), ["Eul's Scepter of Divinity", "E.M.P."], "names with marks");
same(found("Это Riki. BKB-шник Riki's тоже"), ["Riki", "BKB", "Riki"], "marks stuck to a name");
same(found("Rikimaru и Blinker не в счёт"), [], "no names inside words");
const text = "Riki, Power Treads и всё.";
same(cut(text, known).join(""), text, "nothing is lost or repeated");
console.log("OK: names");
