const WORD = /[A-Za-z0-9][A-Za-z0-9'.\-]*/g;
/** The longest name of the game, in words. */
const SPAN = 8;

/**
 * The text cut around known names: every odd part is one. The longest wins, so "Blink Strike" beats "Blink".
 * A lookup per word: one regular expression of every name took a fifth of a second per redraw of a chat.
 */
export function cut(text: string, known: Set<string>): string[] {
  const words = [...text.matchAll(WORD)].map((m) => [m.index, m.index + m[0].length]);
  const parts: string[] = [];
  let done = 0;
  for (let i = 0; i < words.length; i++) {
    const from = words[i][0];
    if (from < done) continue;
    for (let j = Math.min(words.length, i + SPAN) - 1; j >= i; j--) {
      let name = text.slice(from, words[j][1]);
      // A full stop, a possessive or a hyphen may be stuck to the last word: "Riki.", "BKB-шник".
      if (!known.has(name)) name = name.replace(/('s|[.'-]+)$/, "");
      if (known.has(name)) {
        parts.push(text.slice(done, from), name);
        done = from + name.length;
        break;
      }
    }
  }
  parts.push(text.slice(done));
  return parts;
}
